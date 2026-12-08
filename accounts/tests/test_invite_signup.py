"""Tests for the invite link page: validation, signup, headers and the gate."""

import secrets
from collections.abc import Callable
from datetime import timedelta

import pytest
from django.contrib.auth import SESSION_KEY
from django.core.cache import caches
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounts.models import Invite, InviteRedemption, User
from accounts.services.invites import create_invite
from accounts.tests.factories import UserFactory
from accounts.tests.passwords import new_password
from accounts.views.registration_gate import DISABLED_MESSAGE
from core.log.redaction import REDACTED, redact
from core.tests.factories import SiteSettingFactory

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def no_mode_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make sure no REGISTRATION_MODE from the test environment leaks in."""
    monkeypatch.delenv("REGISTRATION_MODE", raising=False)


@pytest.fixture
def set_mode() -> Callable[[str], None]:
    """Return a function that saves the registration mode as the admin does."""

    def save(mode: str) -> None:
        """Save ``mode`` and drop the cached settings."""
        SiteSettingFactory.create(key="REGISTRATION_MODE", value=mode)
        caches["default"].clear()

    return save


def url_for(token: str) -> str:
    """Return the invite page URL for ``token``."""
    return reverse("accounts:invite", args=[token])


def form_data(username: str = "friend") -> dict[str, str]:
    """Return valid invite signup data."""
    password = new_password()
    return {
        "username": username,
        "display_name": "A Friend",
        "email": "friend@example.com",
        "password1": password,
        "password2": password,
    }


def issue(**kwargs: object) -> tuple[str, Invite]:
    """Create an invite and return its token and row."""
    inviter = UserFactory.create()
    issued = create_invite(
        created_by=inviter,
        expires_in=timedelta(days=1),
        **kwargs,  # ty: ignore[invalid-argument-type]  # kwargs forwarded to the service's typed parameters
    )
    return issued.token, issued.invite


def test_valid_invite_shows_the_signup_form(client: Client) -> None:
    """A usable token shows username, display name and password fields."""
    token, _ = issue()
    response = client.get(url_for(token))
    body = response.content.decode()
    assert response.status_code == 200
    for name in ("username", "display_name", "password1", "password2"):
        assert f'name="{name}"' in body


@pytest.mark.parametrize("state", ["unknown", "expired", "revoked", "used_up"])
def test_bad_tokens_all_get_the_same_404(client: Client, state: str) -> None:
    """Unknown, expired, revoked and used-up tokens look identical."""
    token, invite = issue()
    if state == "unknown":
        token = secrets.token_urlsafe(8)
    elif state == "expired":
        Invite.objects.filter(pk=invite.pk).update(
            expires_at=timezone.now() - timedelta(minutes=1)
        )
    elif state == "revoked":
        Invite.objects.filter(pk=invite.pk).update(revoked_at=timezone.now())
    else:
        Invite.objects.filter(pk=invite.pk).update(use_count=1)
    response = client.get(url_for(token))
    assert response.status_code == 404
    assert "doesn't work" in response.content.decode()


def test_post_creates_the_account_and_signs_in(client: Client) -> None:
    """Redeeming makes the user, records who invited them and logs them in."""
    token, invite = issue()
    response = client.post(url_for(token), form_data())
    assert response.status_code == 302
    user = User.objects.get(username="friend")
    assert user.display_name == "A Friend"
    assert user.email == "friend@example.com"
    assert user.invited_by == invite.created_by
    assert client.session[SESSION_KEY] == str(user.pk)
    assert InviteRedemption.objects.filter(invite=invite, user=user).exists()
    invite.refresh_from_db()
    assert invite.use_count == 1


def test_single_use_invite_cannot_be_used_twice(client: Client) -> None:
    """A second visitor with the same single-use link gets the 404 page."""
    token, _ = issue()
    client.post(url_for(token), form_data())
    other = Client()
    response = other.post(url_for(token), form_data("second"))
    assert response.status_code == 404
    assert not User.objects.filter(username="second").exists()


def test_rejected_details_keep_the_invite_unspent(client: Client) -> None:
    """A taken username shows a form error and spends no use."""
    token, invite = issue()
    UserFactory.create(username="friend")
    response = client.post(url_for(token), form_data())
    assert response.status_code == 200
    assert "already exists" in response.content.decode()
    invite.refresh_from_db()
    assert invite.use_count == 0
    assert SESSION_KEY not in client.session


def test_weak_password_is_shown_on_the_password_field(client: Client) -> None:
    """Password validator messages come back on the form, not as a 500."""
    token, invite = issue()
    data = form_data() | {"password1": "12345", "password2": "12345"}
    response = client.post(url_for(token), data)
    assert response.status_code == 200
    assert response.context["form"].errors.get("password1")
    invite.refresh_from_db()
    assert invite.use_count == 0


def test_mismatched_passwords_are_refused(client: Client) -> None:
    """The form checks the confirmation before touching the invite."""
    token, invite = issue()
    data = form_data() | {"password2": new_password()}
    response = client.post(url_for(token), data)
    assert response.status_code == 200
    assert not User.objects.filter(username="friend").exists()
    invite.refresh_from_db()
    assert invite.use_count == 0


def test_signed_in_member_is_sent_to_their_profile(client: Client) -> None:
    """Members do not redeem invites; the invite stays unspent."""
    token, invite = issue()
    client.force_login(UserFactory.create())
    for response in (
        client.get(url_for(token)),
        client.post(url_for(token), form_data()),
    ):
        assert response.status_code == 302
        assert response["Location"] == reverse("accounts:profile")
    invite.refresh_from_db()
    assert invite.use_count == 0


def test_token_stays_out_of_referer_and_caches(client: Client) -> None:
    """Every response sends only the origin as referrer, and is ``no-store``.

    Not ``no-referrer``: browsers then send ``Origin: null`` on the form POST and
    CSRF rejects it, so nobody could sign up from an invite link.
    """
    token, _ = issue()
    for response in (
        client.get(url_for(token)),
        client.get(url_for(secrets.token_urlsafe(8))),
    ):
        assert response["Referrer-Policy"] == "strict-origin"
        assert response["Cache-Control"] == "no-store"


def test_invite_path_is_masked_in_logs() -> None:
    """The log redaction filter masks the token in this page's real URL."""
    token, _ = issue()
    line = f"Not Found: {url_for(token)}"
    assert token not in redact(line)
    assert REDACTED in redact(line)


def test_open_mode_still_accepts_invites(
    client: Client, set_mode: Callable[[str], None]
) -> None:
    """Open registration does not turn invite links off."""
    set_mode("open")
    token, _ = issue()
    assert client.post(url_for(token), form_data()).status_code == 302


def test_disabled_mode_shows_the_closed_message(
    client: Client, set_mode: Callable[[str], None]
) -> None:
    """With registration disabled a valid token gets the 403 closed page."""
    set_mode("disabled")
    token, invite = issue()
    for response in (
        client.get(url_for(token)),
        client.post(url_for(token), form_data()),
    ):
        assert response.status_code == 403
        assert DISABLED_MESSAGE in response.content.decode()
    invite.refresh_from_db()
    assert invite.use_count == 0
    assert not User.objects.filter(username="friend").exists()
