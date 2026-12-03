"""Tests for enforcing REGISTRATION_MODE on the signup and invite pages."""

from collections.abc import Callable

import pytest
from django.contrib.auth import SESSION_KEY
from django.core.cache import caches
from django.test import Client
from django.urls import reverse

from accounts.models import User
from accounts.services.registration import (
    RegistrationMode,
    invite_redemption_allowed,
    public_signup_allowed,
    registration_mode,
)
from accounts.tests.factories import UserFactory
from accounts.tests.passwords import new_password
from accounts.views.registration_gate import DISABLED_MESSAGE, INVITE_ONLY_MESSAGE
from core.tests.factories import SiteSettingFactory

pytestmark = pytest.mark.django_db

SIGNUP_URL = reverse("accounts:signup")
INVITE_URL = reverse("accounts:invite", kwargs={"token": "some-token"})
LOGIN_URL = reverse("accounts:login")


@pytest.fixture(autouse=True)
def no_mode_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make sure no REGISTRATION_MODE from the test environment leaks in."""
    monkeypatch.delenv("REGISTRATION_MODE", raising=False)


@pytest.fixture
def set_mode() -> Callable[[str], None]:
    """Return a function that saves the mode in the database, as the admin does."""

    def save(mode: str) -> None:
        """Save ``mode`` and drop the cached settings."""
        SiteSettingFactory.create(key="REGISTRATION_MODE", value=mode)
        caches["default"].clear()

    return save


def signup_data(username: str = "newbie") -> dict[str, str]:
    """Return valid signup form data."""
    password = new_password()
    return {
        "username": username,
        "display_name": "New Person",
        "password1": password,
        "password2": password,
    }


def test_default_mode_is_invite_only() -> None:
    """With nothing set, signup needs an invite."""
    assert registration_mode() is RegistrationMode.INVITE_ONLY


@pytest.mark.parametrize(
    ("mode", "public", "invites"),
    [
        (RegistrationMode.INVITE_ONLY, False, True),
        (RegistrationMode.OPEN, True, True),
        (RegistrationMode.DISABLED, False, False),
    ],
)
def test_mode_rules(mode: RegistrationMode, public: bool, invites: bool) -> None:
    """Each mode allows public signup and invite redemption as documented."""
    assert public_signup_allowed(mode) is public
    assert invite_redemption_allowed(mode) is invites


def test_unknown_mode_value_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    """If a bad value ever reached the service, signup would stay shut."""
    monkeypatch.setattr(
        "accounts.services.registration.runtime_settings.get_str",
        lambda key: "sometimes",
    )
    assert registration_mode() is RegistrationMode.DISABLED


def test_open_mode_shows_the_signup_page(
    client: Client, set_mode: Callable[[str], None]
) -> None:
    """Anonymous visitors get the form in open mode."""
    set_mode("open")
    response = client.get(SIGNUP_URL)
    assert response.status_code == 200
    assert 'name="username"' in response.content.decode()
    assert 'autocomplete="new-password"' in response.content.decode()


def test_open_mode_signup_creates_and_signs_in_the_user(
    client: Client, set_mode: Callable[[str], None]
) -> None:
    """A valid post makes an account, signs it in and leaves invited_by empty."""
    set_mode("open")
    response = client.post(SIGNUP_URL, signup_data())
    assert response.status_code == 302
    user = User.objects.get(username="newbie")
    assert user.display_name == "New Person"
    assert user.invited_by is None
    assert client.session[SESSION_KEY] == str(user.pk)


def test_open_mode_rejects_a_mismatched_password(
    client: Client, set_mode: Callable[[str], None]
) -> None:
    """Form errors keep the visitor on the page and create nothing."""
    set_mode("open")
    data = signup_data() | {"password2": new_password()}
    response = client.post(SIGNUP_URL, data)
    assert response.status_code == 200
    assert not User.objects.filter(username="newbie").exists()


def test_signed_in_user_is_redirected_from_signup(
    client: Client, set_mode: Callable[[str], None]
) -> None:
    """Members have no use for the signup page."""
    set_mode("open")
    client.force_login(UserFactory.create())
    assert client.get(SIGNUP_URL).status_code == 302


def test_invite_only_mode_refuses_the_signup_page(client: Client) -> None:
    """Without a setting the default applies: signup is refused with an explanation."""
    response = client.get(SIGNUP_URL)
    assert response.status_code == 403
    assert INVITE_ONLY_MESSAGE in response.content.decode()


def test_invite_only_mode_refuses_signup_posts(client: Client) -> None:
    """Posting straight to the URL creates nothing."""
    response = client.post(SIGNUP_URL, signup_data())
    assert response.status_code == 403
    assert not User.objects.filter(username="newbie").exists()


def test_invite_only_mode_lets_invite_links_through(client: Client) -> None:
    """Invite links are the way in, so the page is reachable (no invite is valid yet)."""
    response = client.get(INVITE_URL)
    assert response.status_code == 404
    assert "invite link" in response.content.decode()


def test_disabled_mode_blocks_signup_and_invites(
    client: Client, set_mode: Callable[[str], None]
) -> None:
    """Nothing creates accounts when the host turned registration off."""
    set_mode("disabled")
    for response in (
        client.get(SIGNUP_URL),
        client.post(SIGNUP_URL, signup_data()),
        client.get(INVITE_URL),
        client.post(INVITE_URL, signup_data()),
    ):
        assert response.status_code == 403
        assert DISABLED_MESSAGE in response.content.decode()
    assert not User.objects.filter(username="newbie").exists()


def test_open_mode_also_accepts_invite_links(
    client: Client, set_mode: Callable[[str], None]
) -> None:
    """Open mode keeps invite links working."""
    set_mode("open")
    assert client.get(INVITE_URL).status_code == 404


def test_environment_beats_the_admin_setting(
    client: Client,
    set_mode: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The env var wins, so the host can lock the mode down."""
    set_mode("open")
    monkeypatch.setenv("REGISTRATION_MODE", "disabled")
    assert client.get(SIGNUP_URL).status_code == 403


def test_changing_the_setting_takes_effect_without_a_restart(
    client: Client, set_mode: Callable[[str], None]
) -> None:
    """A later admin change is picked up by the next request."""
    assert client.get(SIGNUP_URL).status_code == 403
    set_mode("open")
    assert client.get(SIGNUP_URL).status_code == 200


def test_login_page_links_to_signup_only_in_open_mode(
    client: Client, set_mode: Callable[[str], None]
) -> None:
    """The sign-in page advertises signup only when anyone can use it."""
    assert SIGNUP_URL not in client.get(LOGIN_URL).content.decode()
    set_mode("open")
    assert SIGNUP_URL in client.get(LOGIN_URL).content.decode()
