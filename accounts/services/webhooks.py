"""Deliver messages to staff-configured webhook endpoints.

``dispatch`` records one :class:`WebhookDelivery` per subscribed endpoint and
enqueues a task for each. A failed delivery is retried by the ``retry_webhooks``
job with growing delays, then given up on. Nothing here ever raises into the
code that caused the event, and no URL, secret or response body is logged or
stored: an error is an exception class name or an HTTP status.
"""

import logging
from contextvars import ContextVar
from datetime import datetime, timedelta
from typing import Final, override
from urllib.parse import urlunsplit

import httpx
from django.conf import settings
from django.db import DatabaseError, IntegrityError, transaction
from django.utils import timezone

from accounts.models import (
    DeliveryStatus,
    WebhookDelivery,
    WebhookEndpoint,
    WebhookEvent,
)
from accounts.services import webhook_payloads
from accounts.services.webhook_endpoints import plain_secret, plain_url, subscribed
from accounts.services.webhook_targets import UnsafeTargetError, check_target
from core.services.features import is_enabled as feature_enabled
from core.services.secret_values import SecretDecryptionError

logger = logging.getLogger(__name__)

# httpx logs every request URL at INFO, and a Discord or Slack URL is a secret.
# This flag mutes that one logger while a webhook is being sent, in this thread
# or task only, so other clients keep their logs.
_sending: ContextVar[bool] = ContextVar("webhook_sending", default=False)


class _MuteWhileSending(logging.Filter):
    """Drop log records from httpx while a webhook request is in flight."""

    @override
    def filter(self, record: logging.LogRecord) -> bool:
        """Return whether the record may be logged."""
        return not _sending.get()


_httpx_logger = logging.getLogger("httpx")
if not any(isinstance(f, _MuteWhileSending) for f in _httpx_logger.filters):
    _httpx_logger.addFilter(_MuteWhileSending())

TIMEOUT_SECONDS: Final = 10.0
# Delay before attempt 2, 3 and 4; after the fourth failure we give up.
RETRY_DELAYS: Final = (
    timedelta(minutes=1),
    timedelta(minutes=5),
    timedelta(minutes=30),
)
MAX_ATTEMPTS: Final = len(RETRY_DELAYS) + 1
# A delivery whose task never ran (a crash, a rollback) is picked up by the sweep.
FIRST_ATTEMPT_GRACE: Final = timedelta(minutes=2)


def http_transport() -> httpx.BaseTransport | None:
    """Return the transport for outgoing requests (a seam for tests)."""
    return None


def _absolute(link: str) -> str:
    """Return ``link`` (a site path) as a full URL, or empty if there is none."""
    if not link:
        return ""
    return f"{str(settings.APP_BASE_URL).rstrip('/')}{link}"


def _enqueue(delivery_id: int) -> None:
    """Hand a delivery to the task queue; a queue failure is logged, not raised."""
    from accounts.tasks.deliver_webhook import (
        deliver_webhook,  # the task imports this module
    )

    try:
        deliver_webhook.enqueue(delivery_id=delivery_id)
    except Exception:
        logger.exception("Could not enqueue webhook delivery %s", delivery_id)


def dispatch(
    event: WebhookEvent,
    *,
    title: str,
    body: str = "",
    link: str = "",
    dedupe_key: str = "",
) -> int:
    """Queue ``event`` for every enabled endpoint subscribed to it.

    With a ``dedupe_key`` an endpoint is told about the same thing once.
    Returns how many deliveries were queued; none while webhooks are switched off.
    """
    if not feature_enabled("webhooks"):
        return 0
    queued = 0
    try:
        endpoints = list(WebhookEndpoint.objects.filter(enabled=True))
    except DatabaseError:
        logger.exception("Could not read webhook endpoints")
        return 0
    for endpoint in endpoints:
        if not subscribed(endpoint, event):
            continue
        try:
            with transaction.atomic():
                delivery = WebhookDelivery.objects.create(
                    endpoint=endpoint,
                    event=event,
                    title=title[:200],
                    body=body[:2000],
                    link=link if link.startswith("/") and len(link) <= 200 else "",
                    dedupe_key=dedupe_key[:100],
                    next_attempt_at=timezone.now() + FIRST_ATTEMPT_GRACE,
                )
        except IntegrityError:
            continue  # already told about this
        except DatabaseError:
            logger.exception("Could not record a webhook delivery for %s", endpoint.pk)
            continue
        queued += 1
        _enqueue(delivery.pk)
    return queued


def _fail(delivery: WebhookDelivery, error: str, *, retry: bool) -> None:
    """Record a failed attempt and schedule the next one if allowed."""
    delivery.last_error = error[:200]
    if retry and delivery.attempts < MAX_ATTEMPTS:
        delivery.status = DeliveryStatus.RETRYING
        delivery.next_attempt_at = timezone.now() + RETRY_DELAYS[delivery.attempts - 1]
    else:
        delivery.status = DeliveryStatus.FAILED
        delivery.next_attempt_at = None
    delivery.save()
    logger.warning(
        "Webhook delivery %s to endpoint %s failed (%s), status %s",
        delivery.pk,
        delivery.endpoint_id,
        error,
        delivery.status,
    )


def attempt(
    delivery: WebhookDelivery, *, transport: httpx.BaseTransport | None = None
) -> bool:
    """Send ``delivery`` once and record the outcome; return whether it was sent.

    While webhooks are switched off nothing is sent and the delivery stays as it
    was, so it goes out if they are switched back on.
    """
    if delivery.status in {DeliveryStatus.SENT, DeliveryStatus.FAILED}:
        return delivery.status == DeliveryStatus.SENT
    if not feature_enabled("webhooks"):
        return False
    endpoint = delivery.endpoint
    delivery.attempts += 1
    if not endpoint.enabled:
        _fail(delivery, "Endpoint is disabled", retry=False)
        return False
    try:
        url = plain_url(endpoint)
        secret = plain_secret(endpoint)
        target = check_target(url, allow_private=endpoint.allow_private)
    except SecretDecryptionError:
        _fail(delivery, "Saved URL cannot be decrypted", retry=False)
        return False
    except UnsafeTargetError as exc:
        _fail(delivery, f"Refused: {exc}", retry=True)
        return False
    message = webhook_payloads.Message(
        event=delivery.event,
        title=delivery.title,
        body=delivery.body,
        url=_absolute(delivery.link),
        site_name=str(settings.SITE_NAME),
        sent_at=delivery.created_at,
    )
    prepared = webhook_payloads.build(endpoint.provider, message, secret)
    # Connect to the address that was checked, keeping the name for the Host
    # header and the TLS check, so DNS cannot change between check and send.
    host = f"[{target.address}]" if ":" in target.address else target.address
    pinned = urlunsplit(
        (target.scheme, f"{host}:{target.port}", target.path_and_query, "", "")
    )
    headers = {**prepared.headers, "Host": f"{target.host}:{target.port}"}
    extensions = {"sni_hostname": target.host} if target.scheme == "https" else {}
    muted = _sending.set(True)
    try:
        with httpx.Client(
            timeout=TIMEOUT_SECONDS,
            follow_redirects=False,
            transport=transport or http_transport(),
        ) as client:
            response = client.post(
                pinned,
                content=prepared.content,
                headers=headers,
                extensions=extensions,
            )
    except httpx.HTTPError as exc:
        # The exception text can contain the URL, so only its class is kept.
        _fail(delivery, type(exc).__name__, retry=True)
        return False
    finally:
        _sending.reset(muted)
    delivery.response_status = response.status_code
    if response.is_success:
        delivery.status = DeliveryStatus.SENT
        delivery.delivered_at = timezone.now()
        delivery.next_attempt_at = None
        delivery.last_error = ""
        delivery.save()
        return True
    transient = response.status_code == httpx.codes.TOO_MANY_REQUESTS or (
        response.status_code >= httpx.codes.INTERNAL_SERVER_ERROR
    )
    _fail(delivery, f"HTTP {response.status_code}", retry=transient)
    return False


def send_test(
    endpoint: WebhookEndpoint, *, transport: httpx.BaseTransport | None = None
) -> WebhookDelivery:
    """Send a test message now (no retries) and return its record."""
    delivery = WebhookDelivery.objects.create(
        endpoint=endpoint,
        event=WebhookEvent.SYNC_FAILED,
        title="Test message",
        body="This is a test from the operations page. No action is needed.",
        link="/ops/webhooks/",
    )
    attempt(delivery, transport=transport)
    if delivery.status == DeliveryStatus.RETRYING:
        # A test is a one-off; do not leave a retry behind.
        delivery.status = DeliveryStatus.FAILED
        delivery.next_attempt_at = None
        delivery.save(update_fields=["status", "next_attempt_at"])
    return delivery


def retry_due(now: datetime | None = None) -> int:
    """Attempt every waiting delivery whose time has come; return how many."""
    if not feature_enabled("webhooks"):
        return 0
    moment = now or timezone.now()
    due = WebhookDelivery.objects.filter(
        status__in=[DeliveryStatus.PENDING, DeliveryStatus.RETRYING],
        next_attempt_at__lte=moment,
    ).select_related("endpoint")
    count = 0
    for delivery in due:
        attempt(delivery)
        count += 1
    return count


def prune_deliveries(days: int, *, now: datetime | None = None) -> int:
    """Delete finished deliveries older than ``days``; return how many."""
    cutoff = (now or timezone.now()) - timedelta(days=days)
    deleted, _ = WebhookDelivery.objects.filter(
        status__in=[DeliveryStatus.SENT, DeliveryStatus.FAILED],
        created_at__lt=cutoff,
    ).delete()
    return deleted
