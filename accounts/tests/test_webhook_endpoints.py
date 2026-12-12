"""Tests for saving webhook endpoints with an encrypted URL and secret."""

import pytest

from accounts.models import WebhookEndpoint, WebhookEvent
from accounts.services import webhook_endpoints, webhook_targets
from accounts.services.webhook_targets import UnsafeTargetError
from accounts.tests.factories import UserFactory, WebhookEndpointFactory
from core.services import secret_values

pytestmark = pytest.mark.django_db

URL = "https://discord.com/api/webhooks/123/very-secret-token"


@pytest.fixture(autouse=True)
def _public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    """Resolve every host to a public address."""
    monkeypatch.setattr(
        webhook_targets, "resolve", lambda host, port: ["93.184.216.34"]
    )


def _save(
    endpoint: WebhookEndpoint | None = None,
    *,
    name: str = "Ops",
    url: str = URL,
    sealed: str = "",
    clear_secret: bool = False,
    events: tuple[str, ...] = (),
    allow_private: bool = False,
) -> WebhookEndpoint:
    """Save with defaults, overridden by the arguments."""
    return webhook_endpoints.save_endpoint(
        endpoint=endpoint,
        name=name,
        provider="discord",
        url=url,
        secret=sealed,
        clear_secret=clear_secret,
        events=events,
        allow_private=allow_private,
        enabled=True,
        user=UserFactory.create(staff=True),
    )


def test_the_url_and_secret_are_stored_encrypted() -> None:
    """Neither value appears in the database in the clear."""
    endpoint = _save(sealed="topsecret")
    assert URL not in endpoint.url_encrypted
    assert "topsecret" not in endpoint.secret_encrypted
    assert webhook_endpoints.plain_url(endpoint) == URL
    assert webhook_endpoints.plain_secret(endpoint) == "topsecret"


def test_only_the_host_is_displayed() -> None:
    """The path of a Discord URL is its secret, so it is never shown."""
    endpoint = _save()
    assert webhook_endpoints.display_host(endpoint) == "discord.com"


def test_display_host_survives_a_lost_key() -> None:
    """An undecryptable URL shows a notice instead of crashing the page."""
    endpoint = WebhookEndpointFactory.create(url_encrypted="garbage")
    assert "cannot be decrypted" in webhook_endpoints.display_host(endpoint)


def test_editing_with_blank_url_and_secret_keeps_them() -> None:
    """Blank means keep, so a name change does not need the URL again."""
    endpoint = _save(sealed="topsecret")
    again = _save(endpoint, name="Renamed", url="", sealed="")
    assert again.pk == endpoint.pk
    assert webhook_endpoints.plain_url(again) == URL
    assert webhook_endpoints.plain_secret(again) == "topsecret"
    assert again.name == "Renamed"


def test_the_secret_can_be_replaced_and_removed() -> None:
    """A new value replaces it, and the checkbox clears it."""
    endpoint = _save(sealed="one")
    assert webhook_endpoints.plain_secret(_save(endpoint, sealed="two")) == "two"
    assert webhook_endpoints.plain_secret(_save(endpoint, clear_secret=True)) == ""


def test_an_unsafe_url_is_not_saved(monkeypatch: pytest.MonkeyPatch) -> None:
    """The guard runs before anything is stored."""
    monkeypatch.setattr(webhook_targets, "resolve", lambda host, port: ["10.0.0.1"])
    with pytest.raises(UnsafeTargetError):
        _save()
    assert WebhookEndpoint.objects.count() == 0


def test_turning_private_targets_off_rechecks_the_stored_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Removing the opt-in cannot leave a private URL behind."""
    monkeypatch.setattr(webhook_targets, "resolve", lambda host, port: ["192.168.1.9"])
    endpoint = _save(url="http://ntfy.home/topic", allow_private=True)
    with pytest.raises(UnsafeTargetError):
        _save(endpoint, url="", allow_private=False)


def test_events_are_limited_to_known_ones() -> None:
    """Unknown values are dropped; the order is the declared one."""
    endpoint = _save(events=("lock_recap", "bogus", "sync_failed"))
    assert endpoint.events == ["sync_failed", "lock_recap"]


def test_an_empty_event_list_means_every_event() -> None:
    """Subscriptions: empty is all, otherwise exact."""
    everything = WebhookEndpointFactory.build(events=[])
    some = WebhookEndpointFactory.build(events=[WebhookEvent.LOCK_RECAP])
    assert webhook_endpoints.subscribed(everything, WebhookEvent.SYNC_FAILED)
    assert not webhook_endpoints.subscribed(some, WebhookEvent.SYNC_FAILED)
    assert secret_values.decrypt(WebhookEndpointFactory.build().url_encrypted)
