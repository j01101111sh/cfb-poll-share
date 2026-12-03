"""Tests for the email reset flow, which exists only when email is set up."""

from collections.abc import Generator

import pytest
from django.core import mail
from django.test import Client, override_settings
from django.urls import reverse

from accounts.models import PasswordResetLink
from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from accounts.tests.passwords import new_password

pytestmark = pytest.mark.django_db

REQUEST_URL = reverse("accounts:password-reset")
SENT_URL = reverse("accounts:password-reset-sent")


@pytest.fixture(autouse=True)
def email_on() -> Generator[None]:
    """Switch the flow on for these tests; the disabled case overrides it."""
    with override_settings(EMAIL_RESET_ENABLED=True):
        yield


def test_disabled_without_email_url(client: Client) -> None:
    """With no EMAIL_URL both pages are 404s and nothing is sent."""
    with override_settings(EMAIL_RESET_ENABLED=False):
        assert client.get(REQUEST_URL).status_code == 404
        assert client.post(REQUEST_URL, {"email": "a@example.com"}).status_code == 404
        assert client.get(SENT_URL).status_code == 404
    assert mail.outbox == []


def test_request_page_renders(client: Client) -> None:
    """The form is in the base layout."""
    response = client.get(REQUEST_URL)
    assert response.status_code == 200
    assert 'name="email"' in response.content.decode()


def test_matching_account_gets_an_email_with_a_working_link(client: Client) -> None:
    """The mail holds a link that sets a new password."""
    user = UserFactory.create(email="member@example.com")
    response = client.post(REQUEST_URL, {"email": "MEMBER@example.com"})
    assert response.status_code == 302
    assert response["Location"] == SENT_URL
    assert len(mail.outbox) == 1
    message = mail.outbox[0]
    assert message.to == ["member@example.com"]
    link = next(
        word for word in message.body.split() if word.startswith("http://localhost")
    )
    new = new_password()
    path = link.removeprefix("http://localhost:8000")
    assert (
        client.post(path, {"new_password1": new, "new_password2": new}).status_code
        == 302
    )
    user.refresh_from_db()
    assert user.check_password(new)


def test_response_is_identical_for_unknown_and_inactive_addresses(
    client: Client,
) -> None:
    """The visitor cannot tell whether an address has an account."""
    UserFactory.create(email="real@example.com")
    UserFactory.create(email="gone@example.com", is_active=False)
    responses = [
        client.post(REQUEST_URL, {"email": address})
        for address in ("real@example.com", "nobody@example.com", "gone@example.com")
    ]
    assert {(r.status_code, r["Location"]) for r in responses} == {(302, SENT_URL)}
    assert len(mail.outbox) == 1


def test_sent_page_says_the_same_thing_for_everyone(client: Client) -> None:
    """The confirmation hedges with "if an account uses that address"."""
    html = client.get(SENT_URL).content.decode()
    assert "If an account uses that address" in html
    assert "24 hours" in html


def test_user_without_an_email_is_never_matched(client: Client) -> None:
    """A blank address in the form (invalid) or on accounts matches nothing."""
    UserFactory.create(email="")
    response = client.post(REQUEST_URL, {"email": ""})
    assert response.status_code == 200
    assert mail.outbox == []


def test_invalid_address_shows_a_form_error(client: Client) -> None:
    """Format errors are shown; they say nothing about accounts."""
    response = client.post(REQUEST_URL, {"email": "not-an-email"})
    assert response.status_code == 200
    assert 'role="alert"' in response.content.decode()


def test_requests_are_limited_per_ip(client: Client) -> None:
    """After five requests no more mail goes out, but the answer is unchanged."""
    UserFactory.create(email="member@example.com")
    for _ in range(7):
        response = client.post(REQUEST_URL, {"email": "member@example.com"})
        assert response["Location"] == SENT_URL
    assert len(mail.outbox) == 5


def test_requesting_again_replaces_the_earlier_link(client: Client) -> None:
    """Only the newest emailed link stays usable."""
    UserFactory.create(email="member@example.com")
    client.post(REQUEST_URL, {"email": "member@example.com"})
    client.post(REQUEST_URL, {"email": "member@example.com"})
    assert PasswordResetLink.objects.filter(used_at__isnull=True).count() == 1


def test_email_flow_does_not_touch_the_password_until_the_link_is_used(
    client: Client,
) -> None:
    """Asking for a link leaves the current password working."""
    user = UserFactory.create(email="member@example.com")
    client.post(REQUEST_URL, {"email": "member@example.com"})
    user.refresh_from_db()
    assert user.check_password(DEFAULT_PASSWORD)
