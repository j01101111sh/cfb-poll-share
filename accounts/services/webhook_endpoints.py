"""Create and change webhook endpoints, keeping the URL and secret encrypted."""

import logging
from collections.abc import Iterable
from urllib.parse import urlsplit

from accounts.models import User, WebhookEndpoint, WebhookEvent
from accounts.services.webhook_targets import check_target
from core.services import secret_values

logger = logging.getLogger(__name__)


def event_values(events: Iterable[str]) -> list[str]:
    """Return ``events`` limited to known events, in declaration order."""
    wanted = set(events)
    return [value for value in WebhookEvent.values if value in wanted]


def subscribed(endpoint: WebhookEndpoint, event: str) -> bool:
    """Return whether ``endpoint`` wants ``event`` (an empty list means all)."""
    return not endpoint.events or event in endpoint.events


def plain_url(endpoint: WebhookEndpoint) -> str:
    """Return the endpoint's URL in the clear. Never log or display it.

    Raises:
        SecretDecryptionError: If the encryption key changed since it was saved.
    """
    return secret_values.decrypt(endpoint.url_encrypted)


def plain_secret(endpoint: WebhookEndpoint) -> str:
    """Return the endpoint's secret in the clear, or an empty string."""
    if not endpoint.secret_encrypted:
        return ""
    return secret_values.decrypt(endpoint.secret_encrypted)


def display_host(endpoint: WebhookEndpoint) -> str:
    """Return only the host of the URL, which is safe to show staff.

    The path of a Discord or Slack URL is the secret, so it is never shown.
    """
    try:
        return urlsplit(plain_url(endpoint)).hostname or ""
    except secret_values.SecretDecryptionError:
        return "(cannot be decrypted)"


def save_endpoint(
    *,
    endpoint: WebhookEndpoint | None,
    name: str,
    provider: str,
    url: str,
    secret: str,
    clear_secret: bool,
    events: Iterable[str],
    allow_private: bool,
    enabled: bool,
    user: User,
) -> WebhookEndpoint:
    """Save a new endpoint, or change ``endpoint``.

    A blank ``url`` or ``secret`` keeps the stored one when editing. The URL is
    checked with the SSRF guard first.

    Raises:
        UnsafeTargetError: If the URL is refused.
    """
    row = endpoint or WebhookEndpoint(created_by=user)
    # Re-check the stored URL too: allow_private may just have been turned off.
    effective_url = url.strip() or (plain_url(row) if endpoint else "")
    check_target(effective_url, allow_private=allow_private)
    row.name = name
    row.provider = provider
    row.events = event_values(events)
    row.allow_private = allow_private
    row.enabled = enabled
    if url.strip():
        row.url_encrypted = secret_values.encrypt(url.strip())
    if clear_secret:
        row.secret_encrypted = ""  # nosec B105  # clearing a stored token, not a password
    elif secret.strip():
        row.secret_encrypted = secret_values.encrypt(secret.strip())
    row.save()
    logger.info("Webhook endpoint %s saved by user %s", row.pk, user.pk)
    return row
