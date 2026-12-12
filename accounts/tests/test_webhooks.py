"""Tests for dispatching, sending and retrying webhook deliveries."""

import json
import logging
from collections.abc import Callable
from datetime import timedelta

import httpx
import pytest
from django.tasks import Task
from django.utils import timezone

from accounts.models import (
    DeliveryStatus,
    NotificationKind,
    NotificationPreference,
    WebhookDelivery,
    WebhookEndpoint,
    WebhookEvent,
    WebhookProvider,
)
from accounts.services import webhook_targets, webhooks
from accounts.services.notifications import notify_staff
from accounts.tests.factories import (
    UserFactory,
    WebhookDeliveryFactory,
    WebhookEndpointFactory,
)
from accounts.tests.factories.webhook import EXAMPLE_URL
from core.services import secret_values

pytestmark = pytest.mark.django_db

Handler = Callable[[httpx.Request], httpx.Response]


class Sender:
    """Stands in for the network: records requests and answers with ``handler``."""

    def __init__(self) -> None:
        """Answer 204 until told otherwise."""
        self.requests: list[httpx.Request] = []
        self.handler: Handler = lambda request: httpx.Response(204)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        """Record the request and answer it."""
        self.requests.append(request)
        return self.handler(request)


@pytest.fixture
def sender(monkeypatch: pytest.MonkeyPatch) -> Sender:
    """Route outgoing requests to a recorder and resolve every host publicly."""
    recorder = Sender()
    monkeypatch.setattr(
        webhooks, "http_transport", lambda: httpx.MockTransport(recorder)
    )
    monkeypatch.setattr(
        webhook_targets, "resolve", lambda host, port: ["93.184.216.34"]
    )
    return recorder


def _dispatch(**kwargs: str) -> int:
    """Dispatch a sync-failed event with defaults."""
    return webhooks.dispatch(
        WebhookEvent.SYNC_FAILED,
        title="Sync failed",
        body="Look",
        link="/ops/",
        **kwargs,
    )


def test_a_dispatch_sends_to_the_checked_address(sender: Sender) -> None:
    """The request goes to the resolved IP, with the host name in the headers."""
    endpoint = WebhookEndpointFactory.create()
    assert _dispatch() == 1
    delivery = WebhookDelivery.objects.get(endpoint=endpoint)
    assert delivery.status == DeliveryStatus.SENT
    assert delivery.attempts == 1
    assert delivery.response_status == 204
    request = sender.requests[0]
    assert request.url.host == "93.184.216.34"
    assert request.headers["host"] == "hooks.example.com:443"
    assert request.url.path == "/services/T0/B0/token-0123456789"
    body = json.loads(request.content)
    assert body["title"] == "Sync failed"
    assert body["url"].endswith("/ops/")


def test_only_enabled_subscribed_endpoints_get_a_message(sender: Sender) -> None:
    """Disabled endpoints and unsubscribed events are skipped."""
    WebhookEndpointFactory.create(enabled=False)
    WebhookEndpointFactory.create(events=[WebhookEvent.LOCK_RECAP])
    wanted = WebhookEndpointFactory.create(events=[WebhookEvent.SYNC_FAILED])
    everything = WebhookEndpointFactory.create(events=[])
    assert _dispatch() == 2
    assert {d.endpoint_id for d in WebhookDelivery.objects.all()} == {
        wanted.pk,
        everything.pk,
    }


def test_a_dedupe_key_tells_an_endpoint_once(sender: Sender) -> None:
    """The same key is not sent to the same endpoint twice."""
    WebhookEndpointFactory.create()
    assert _dispatch(dedupe_key="quota-2031-09") == 1
    assert _dispatch(dedupe_key="quota-2031-09") == 0
    assert len(sender.requests) == 1


def test_a_server_error_is_retried_with_growing_delays(sender: Sender) -> None:
    """A 500 waits one minute, then five, then thirty, then gives up."""
    sender.handler = lambda request: httpx.Response(500)
    WebhookEndpointFactory.create()
    _dispatch()
    delivery = WebhookDelivery.objects.get()
    assert delivery.last_error == "HTTP 500"
    for delay in webhooks.RETRY_DELAYS:
        assert delivery.status == DeliveryStatus.RETRYING
        assert delivery.next_attempt_at is not None
        wait = delivery.next_attempt_at - timezone.now()
        assert delay - timedelta(seconds=5) <= wait <= delay
        webhooks.attempt(delivery)
    assert delivery.attempts == webhooks.MAX_ATTEMPTS
    assert delivery.status == DeliveryStatus.FAILED
    assert delivery.next_attempt_at is None


def test_a_client_error_is_not_retried(sender: Sender) -> None:
    """A 404 means the URL is wrong; retrying would not help."""
    sender.handler = lambda request: httpx.Response(404)
    WebhookEndpointFactory.create()
    _dispatch()
    delivery = WebhookDelivery.objects.get()
    assert delivery.status == DeliveryStatus.FAILED
    assert delivery.attempts == 1


def test_rate_limiting_is_retried(sender: Sender) -> None:
    """A 429 is transient."""
    sender.handler = lambda request: httpx.Response(429)
    WebhookEndpointFactory.create()
    _dispatch()
    assert WebhookDelivery.objects.get().status == DeliveryStatus.RETRYING


def test_a_network_error_keeps_only_the_class_name(sender: Sender) -> None:
    """The error text could contain the URL, so it is not stored."""

    def boom(request: httpx.Request) -> httpx.Response:
        """Fail the way a dead host does."""
        raise httpx.ConnectError(f"cannot reach {request.url}")

    sender.handler = boom
    WebhookEndpointFactory.create()
    _dispatch()
    delivery = WebhookDelivery.objects.get()
    assert delivery.status == DeliveryStatus.RETRYING
    assert delivery.last_error == "ConnectError"


def test_redirects_are_not_followed(sender: Sender) -> None:
    """A 302 is a failed delivery, so a redirect cannot reach another address."""
    sender.handler = lambda request: httpx.Response(
        302, headers={"location": "http://169.254.169.254/"}
    )
    WebhookEndpointFactory.create()
    _dispatch()
    assert len(sender.requests) == 1
    assert WebhookDelivery.objects.get().status == DeliveryStatus.FAILED


def test_a_target_that_became_private_is_refused(
    sender: Sender, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The guard runs at send time, so a DNS change to a private address is caught."""
    monkeypatch.setattr(webhook_targets, "resolve", lambda host, port: ["10.0.0.5"])
    WebhookEndpointFactory.create()
    _dispatch()
    delivery = WebhookDelivery.objects.get()
    assert not sender.requests
    assert delivery.status == DeliveryStatus.RETRYING
    assert delivery.last_error.startswith("Refused")


def test_private_targets_are_used_when_allowed(
    sender: Sender, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A self-hosted ntfy on a private address works with the opt-in."""
    monkeypatch.setattr(webhook_targets, "resolve", lambda host, port: ["192.168.1.9"])
    WebhookEndpointFactory.create(allow_private=True)
    _dispatch()
    assert WebhookDelivery.objects.get().status == DeliveryStatus.SENT


def test_an_ipv6_address_is_bracketed(
    sender: Sender, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A v6 answer produces a valid URL."""
    monkeypatch.setattr(
        webhook_targets, "resolve", lambda host, port: ["2606:2800:220:1::1"]
    )
    WebhookEndpointFactory.create()
    _dispatch()
    assert WebhookDelivery.objects.get().status == DeliveryStatus.SENT
    assert sender.requests[0].url.host == "2606:2800:220:1::1"


def test_a_disabled_endpoint_fails_a_waiting_delivery() -> None:
    """Switching an endpoint off stops what was already queued."""
    delivery = WebhookDeliveryFactory.create(endpoint__enabled=False)
    assert webhooks.attempt(delivery) is False
    assert delivery.status == DeliveryStatus.FAILED


def test_an_undecryptable_url_fails_without_retry(sender: Sender) -> None:
    """After the encryption key changes the URL is lost; retries would not help."""
    delivery = WebhookDeliveryFactory.create(endpoint__url_encrypted="garbage")
    assert webhooks.attempt(delivery) is False
    assert delivery.status == DeliveryStatus.FAILED
    assert "decrypted" in delivery.last_error


def test_a_finished_delivery_is_not_sent_again(sender: Sender) -> None:
    """Attempting a sent or abandoned delivery does nothing."""
    sent = WebhookDeliveryFactory.create(status=DeliveryStatus.SENT)
    gave_up = WebhookDeliveryFactory.create(status=DeliveryStatus.FAILED)
    assert webhooks.attempt(sent) is True
    assert webhooks.attempt(gave_up) is False
    assert not sender.requests


def test_retry_due_sends_what_is_waiting_and_forgotten(sender: Sender) -> None:
    """A delivery whose task never ran is sent by the sweep once it is due."""
    due = WebhookDeliveryFactory.create(
        next_attempt_at=timezone.now() - timedelta(minutes=1)
    )
    later = WebhookDeliveryFactory.create(
        next_attempt_at=timezone.now() + timedelta(hours=1)
    )
    assert webhooks.retry_due() == 1
    due.refresh_from_db()
    later.refresh_from_db()
    assert due.status == DeliveryStatus.SENT
    assert later.status == DeliveryStatus.PENDING


def test_the_retry_task_runs_the_sweep(sender: Sender) -> None:
    """The scheduled task returns how many deliveries it attempted."""
    from accounts.tasks.retry_webhooks import (
        retry_webhooks,  # keep the task import local
    )

    WebhookDeliveryFactory.create(next_attempt_at=timezone.now() - timedelta(minutes=1))
    assert retry_webhooks.enqueue().return_value == 1


def test_the_delivery_task_ignores_a_vanished_delivery(sender: Sender) -> None:
    """A deleted endpoint cascades its deliveries away; the task does not crash."""
    from accounts.tasks.deliver_webhook import (
        deliver_webhook,  # keep the task import local
    )

    assert deliver_webhook.enqueue(delivery_id=999_999).return_value is False


def test_the_url_and_secret_never_reach_the_logs(
    sender: Sender, caplog: pytest.LogCaptureFixture
) -> None:
    """Neither a URL, its token nor the secret is logged, even on failure."""
    sender.handler = lambda request: httpx.Response(500)
    endpoint = WebhookEndpointFactory.create(
        secret_encrypted=secret_values.encrypt("hunter2-secret")
    )
    with caplog.at_level(logging.DEBUG):
        _dispatch()
    text = caplog.text
    assert "token-0123456789" not in text
    assert "hooks.example.com" not in text
    assert "hunter2-secret" not in text
    assert str(endpoint.pk) in text


def test_the_stored_url_is_encrypted() -> None:
    """The database never holds the plain URL."""
    endpoint = WebhookEndpointFactory.create()
    assert EXAMPLE_URL not in endpoint.url_encrypted
    assert "token-0123456789" not in endpoint.url_encrypted


def test_a_test_message_is_sent_once_and_never_retried(sender: Sender) -> None:
    """A failed test is final, so it leaves nothing behind for the sweep."""
    sender.handler = lambda request: httpx.Response(503)
    endpoint = WebhookEndpointFactory.create(provider=WebhookProvider.DISCORD)
    delivery = webhooks.send_test(endpoint, transport=httpx.MockTransport(sender))
    assert delivery.status == DeliveryStatus.FAILED
    assert delivery.next_attempt_at is None
    assert webhooks.retry_due() == 0


def test_prune_deletes_old_finished_deliveries_only() -> None:
    """Waiting deliveries are kept however old."""
    old = timezone.now() - timedelta(days=100)
    done = WebhookDeliveryFactory.create(status=DeliveryStatus.SENT)
    waiting = WebhookDeliveryFactory.create(status=DeliveryStatus.RETRYING)
    WebhookDelivery.objects.update(created_at=old)
    assert webhooks.prune_deliveries(90) == 1
    assert not WebhookDelivery.objects.filter(pk=done.pk).exists()
    assert WebhookDelivery.objects.filter(pk=waiting.pk).exists()


def test_staff_alerts_reach_webhooks_even_if_staff_muted_the_inbox(
    sender: Sender,
) -> None:
    """``notify_staff`` sends alert kinds to endpoints whatever staff chose."""
    staff = UserFactory.create(staff=True)
    NotificationPreference.objects.create(
        user=staff, kind=NotificationKind.QUOTA_WARNING, enabled=False
    )
    WebhookEndpointFactory.create()
    notify_staff(
        NotificationKind.QUOTA_WARNING,
        title="Quota at 80%",
        link="/ops/",
        dedupe_key="quota-80",
    )
    assert len(sender.requests) == 1
    assert json.loads(sender.requests[0].content)["event"] == "quota_warning"


def test_kinds_without_a_webhook_event_are_not_sent(sender: Sender) -> None:
    """A forum report holds member text, so it never leaves the instance."""
    UserFactory.create(staff=True)
    WebhookEndpointFactory.create()
    notify_staff(NotificationKind.FORUM_REPORT, title="Post reported")
    assert not sender.requests


def test_a_broken_queue_does_not_break_the_event(
    sender: Sender, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If enqueueing fails the delivery stays pending for the sweep."""

    def broken(self: Task[..., object], *args: object, **kwargs: object) -> None:
        """Fail like a queue that is down."""
        raise RuntimeError("queue down")

    monkeypatch.setattr(Task, "enqueue", broken)
    WebhookEndpointFactory.create()
    assert _dispatch() == 1
    assert WebhookDelivery.objects.get().status == DeliveryStatus.PENDING


def test_endpoint_str_has_no_url() -> None:
    """The model's text form is its name only."""
    endpoint = WebhookEndpointFactory.create(name="Ops channel")
    assert str(endpoint) == "Ops channel"
    delivery = WebhookDeliveryFactory.create(endpoint=endpoint)
    assert "hooks.example.com" not in str(delivery)
    assert WebhookEndpoint.objects.count() == 1
