"""Tests for the staff pages that manage webhook endpoints."""

from urllib.parse import urlsplit

import httpx
import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from accounts.models import DeliveryStatus, WebhookDelivery, WebhookEndpoint
from accounts.services import webhook_endpoints, webhook_targets, webhooks
from accounts.tests.factories import (
    UserFactory,
    WebhookDeliveryFactory,
    WebhookEndpointFactory,
)
from accounts.tests.factories.user import DEFAULT_PASSWORD
from accounts.tests.factories.webhook import EXAMPLE_URL

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]

URL = "https://discord.com/api/webhooks/123/very-secret-token"


@pytest.fixture(autouse=True)
def _public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    """Resolve every host to a public address and answer every send with 204."""
    monkeypatch.setattr(
        webhook_targets, "resolve", lambda host, port: ["93.184.216.34"]
    )
    monkeypatch.setattr(
        webhooks,
        "http_transport",
        lambda: httpx.MockTransport(lambda request: httpx.Response(204)),
    )


def _client(**traits: bool) -> Client:
    """Return a client signed in as a new user with ``traits``."""
    client = Client()
    user = UserFactory.create(**traits)
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def _urls(endpoint: WebhookEndpoint) -> list[tuple[str, str]]:
    """Return every webhook page as (method, url)."""
    return [
        ("get", reverse("core:ops-webhooks")),
        ("get", reverse("core:ops-webhook-new")),
        ("post", reverse("core:ops-webhook-new")),
        ("get", reverse("core:ops-webhook-edit", args=[endpoint.pk])),
        ("post", reverse("core:ops-webhook-edit", args=[endpoint.pk])),
        ("post", reverse("core:ops-webhook-test", args=[endpoint.pk])),
        ("post", reverse("core:ops-webhook-delete", args=[endpoint.pk])),
    ]


@pytest.mark.parametrize("who", ["anonymous", "member"])
def test_only_staff_can_use_the_pages(who: str) -> None:
    """Anonymous visitors go to login, members get 404, and nothing changes."""
    endpoint = WebhookEndpointFactory.create()
    client = Client() if who == "anonymous" else _client()
    for method, url in _urls(endpoint):
        response = getattr(client, method)(url, {"name": "x"})
        expected = 302 if who == "anonymous" else 404
        assert response.status_code == expected, (method, url)
    assert WebhookEndpoint.objects.count() == 1
    assert WebhookDelivery.objects.count() == 0


def test_staff_see_the_list_without_the_url() -> None:
    """The page shows the host, never the path that holds the token."""
    WebhookEndpointFactory.create(name="Ops channel")
    page = _client(staff=True).get(reverse("core:ops-webhooks"))
    html = page.content.decode()
    assert page.status_code == 200
    assert "Ops channel" in html
    assert urlsplit(EXAMPLE_URL).hostname in html.split()
    assert "token-0123456789" not in html


def test_the_empty_list_says_so() -> None:
    """With no endpoints the page explains."""
    page = _client(staff=True).get(reverse("core:ops-webhooks"))
    assert "No endpoints yet." in page.content.decode()


def test_staff_can_add_an_endpoint() -> None:
    """A valid form stores the endpoint encrypted and returns to the list."""
    client = _client(staff=True)
    response = client.post(
        reverse("core:ops-webhook-new"),
        {
            "name": "Discord",
            "provider": "discord",
            "url": URL,
            "events": ["sync_failed"],
            "enabled": "on",
        },
    )
    assert response.status_code == 302
    endpoint = WebhookEndpoint.objects.get()
    assert endpoint.events == ["sync_failed"]
    assert endpoint.created_by is not None
    assert webhook_endpoints.plain_url(endpoint) == URL


def test_adding_needs_a_url_and_a_unique_name() -> None:
    """The form explains what is missing."""
    WebhookEndpointFactory.create(name="Taken")
    client = _client(staff=True)
    page = client.post(
        reverse("core:ops-webhook-new"),
        {"name": "taken", "provider": "slack", "url": ""},
    )
    html = page.content.decode()
    assert page.status_code == 200
    assert "Enter the URL." in html
    assert "already exists" in html


def test_an_unsafe_url_is_shown_as_a_form_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A private target is refused with a reason and nothing is saved."""
    monkeypatch.setattr(webhook_targets, "resolve", lambda host, port: ["10.0.0.5"])
    page = _client(staff=True).post(
        reverse("core:ops-webhook-new"),
        {"name": "Home", "provider": "ntfy", "url": "https://ntfy.home/topic"},
    )
    assert page.status_code == 200
    assert "private or loopback" in page.content.decode()
    assert WebhookEndpoint.objects.count() == 0


def test_the_edit_page_never_shows_the_url_or_secret() -> None:
    """The saved values are hidden; the form starts from the other fields."""
    endpoint = WebhookEndpointFactory.create(name="Ops channel")
    WebhookDeliveryFactory.create(endpoint=endpoint, last_error="HTTP 500")
    page = _client(staff=True).get(reverse("core:ops-webhook-edit", args=[endpoint.pk]))
    html = page.content.decode()
    assert page.status_code == 200
    assert "Ops channel" in html
    assert "Recent deliveries" in html
    assert EXAMPLE_URL not in html
    assert "token-0123456789" not in html


def test_the_edit_form_starts_from_the_saved_values() -> None:
    """Regression for #628: name, service, events and flags are prefilled."""
    endpoint = WebhookEndpointFactory.create(
        name="Ops channel",
        provider="ntfy",
        events=["lock_recap"],
        allow_private=True,
        enabled=False,
    )
    response = _client(staff=True).get(
        reverse("core:ops-webhook-edit", args=[endpoint.pk])
    )
    assert response.context["form"].initial == {
        "name": "Ops channel",
        "provider": "ntfy",
        "events": ["lock_recap"],
        "allow_private": True,
        "enabled": False,
    }


def test_editing_keeps_the_url_when_left_blank() -> None:
    """A rename does not lose the saved URL."""
    endpoint = WebhookEndpointFactory.create(name="Old")
    response = _client(staff=True).post(
        reverse("core:ops-webhook-edit", args=[endpoint.pk]),
        {"name": "New", "provider": "generic", "url": "", "enabled": "on"},
    )
    assert response.status_code == 302
    endpoint.refresh_from_db()
    assert endpoint.name == "New"
    assert webhook_endpoints.plain_url(endpoint) == EXAMPLE_URL


def test_editing_a_missing_endpoint_is_a_404() -> None:
    """An unknown id answers 404 to staff."""
    response = _client(staff=True).get(reverse("core:ops-webhook-edit", args=[999]))
    assert response.status_code == 404


def test_the_test_button_sends_and_reports() -> None:
    """A good endpoint gets one delivery recorded as sent."""
    endpoint = WebhookEndpointFactory.create()
    response = _client(staff=True).post(
        reverse("core:ops-webhook-test", args=[endpoint.pk]), follow=True
    )
    assert "Test message sent" in response.content.decode()
    assert WebhookDelivery.objects.get(endpoint=endpoint).status == DeliveryStatus.SENT


def test_the_test_button_reports_a_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    """A rejected test shows the status code, not the URL."""
    monkeypatch.setattr(
        webhooks,
        "http_transport",
        lambda: httpx.MockTransport(lambda request: httpx.Response(401)),
    )
    endpoint = WebhookEndpointFactory.create()
    response = _client(staff=True).post(
        reverse("core:ops-webhook-test", args=[endpoint.pk]), follow=True
    )
    html = response.content.decode()
    assert "failed: HTTP 401" in html
    assert "token-0123456789" not in html


def test_staff_can_delete_an_endpoint_and_its_history() -> None:
    """Deleting cascades to its deliveries."""
    endpoint = WebhookEndpointFactory.create()
    WebhookDeliveryFactory.create(endpoint=endpoint)
    response = _client(staff=True).post(
        reverse("core:ops-webhook-delete", args=[endpoint.pk])
    )
    assert response.status_code == 302
    assert WebhookEndpoint.objects.count() == 0
    assert WebhookDelivery.objects.count() == 0


def test_the_dashboard_links_to_the_page() -> None:
    """Staff can find the page from the operations dashboard."""
    page = _client(staff=True).get(reverse("core:ops-dashboard"))
    assert reverse("core:ops-webhooks") in page.content.decode()


def test_list_queries_do_not_grow_with_endpoints() -> None:
    """The last delivery of every endpoint comes from one query."""
    client = _client(is_staff=True)
    newest = []

    def add_endpoint() -> None:
        """Add an endpoint with an older and a newer delivery."""
        endpoint = WebhookEndpointFactory.create()
        WebhookDeliveryFactory.create(endpoint=endpoint)
        newest.append(WebhookDeliveryFactory.create(endpoint=endpoint))

    add_endpoint()
    # The first request after signing in also saves the session.
    client.get(reverse("core:ops-webhooks"))
    with CaptureQueriesContext(connection) as one:
        client.get(reverse("core:ops-webhooks"))
    add_endpoint()
    add_endpoint()
    with CaptureQueriesContext(connection) as three:
        response = client.get(reverse("core:ops-webhooks"))

    assert len(three) == len(one)
    assert {row["last"].pk for row in response.context["rows"]} == {
        delivery.pk for delivery in newest
    }
