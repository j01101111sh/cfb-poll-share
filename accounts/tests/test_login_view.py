"""Tests for the sign-in page."""

import logging

import pytest
from django.contrib.auth import SESSION_KEY
from django.test import Client, override_settings
from django.urls import reverse

from accounts.forms.login import INVALID_LOGIN, TOO_MANY_ATTEMPTS
from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from accounts.tests.passwords import new_password

pytestmark = pytest.mark.django_db

LOGIN_URL = reverse("accounts:login")


def post_login(client: Client, username: str, password: str, **extra: str) -> str:
    """Post the sign-in form and return the response HTML."""
    response = client.post(
        LOGIN_URL, {"username": username, "password": password, **extra}
    )
    return response.content.decode()


def test_login_page_renders_in_the_base_layout(client: Client) -> None:
    """The page extends the base layout and has a labelled form."""
    response = client.get(LOGIN_URL)
    html = response.content.decode()
    assert response.status_code == 200
    assert '<main id="main"' in html
    assert 'name="username"' in html
    assert 'autocomplete="current-password"' in html
    assert 'type="submit"' in html


def test_login_signs_in_and_redirects(client: Client) -> None:
    """Correct credentials start a session and go to LOGIN_REDIRECT_URL."""
    user = UserFactory.create()
    response = client.post(
        LOGIN_URL, {"username": user.username, "password": DEFAULT_PASSWORD}
    )
    assert response.status_code == 302
    assert response["Location"] == "/"
    assert client.session[SESSION_KEY] == str(user.pk)


def test_login_follows_a_safe_next_and_ignores_an_unsafe_one(client: Client) -> None:
    """``next`` works for local paths only."""
    user = UserFactory.create()
    creds = {"username": user.username, "password": DEFAULT_PASSWORD}
    safe = client.post(LOGIN_URL, {**creds, "next": "/ui-kit/"})
    assert safe["Location"] == "/ui-kit/"
    client.logout()
    unsafe = client.post(LOGIN_URL, {**creds, "next": "https://evil.example/"})
    assert unsafe["Location"] == "/"


def test_signed_in_visitor_is_redirected_away_from_login(client: Client) -> None:
    """Visiting the sign-in page while signed in skips it."""
    client.force_login(UserFactory.create())
    assert client.get(LOGIN_URL).status_code == 302


def test_wrong_password_unknown_user_and_inactive_user_look_identical(
    client: Client,
) -> None:
    """Nothing in the response says whether the username exists."""
    real = UserFactory.create()
    inactive = UserFactory.create(is_active=False)
    wrong_password = post_login(client, real.username, new_password())
    unknown_user = post_login(client, "nobody-here", new_password())
    inactive_user = post_login(client, inactive.username, DEFAULT_PASSWORD)
    for html in (wrong_password, unknown_user, inactive_user):
        assert INVALID_LOGIN in html
        assert SESSION_KEY not in client.session
    assert wrong_password.count("alert") == unknown_user.count("alert")
    assert unknown_user.count("alert") == inactive_user.count("alert")


def test_username_is_locked_out_after_too_many_failures(client: Client) -> None:
    """The sixth try is refused, even with the right password."""
    user = UserFactory.create()
    for _ in range(5):
        assert INVALID_LOGIN in post_login(client, user.username, new_password())
    html = post_login(client, user.username, DEFAULT_PASSWORD)
    assert TOO_MANY_ATTEMPTS in html
    assert SESSION_KEY not in client.session


def test_lockout_message_is_the_same_for_a_username_that_does_not_exist(
    client: Client,
) -> None:
    """Unknown usernames are counted and locked the same way."""
    for _ in range(5):
        post_login(client, "ghost", new_password())
    assert TOO_MANY_ATTEMPTS in post_login(client, "ghost", new_password())


def test_username_counting_ignores_case_and_surrounding_space(client: Client) -> None:
    """Retyping the name in another case does not dodge the limit."""
    user = UserFactory.create(username="casey")
    for variant in ("casey", "CASEY", " Casey ", "cAsEy", "casey"):
        post_login(client, variant, new_password())
    assert TOO_MANY_ATTEMPTS in post_login(client, "casey", DEFAULT_PASSWORD)
    assert user.is_active


@override_settings(LOGIN_MAX_FAILURES_PER_IP=3)
def test_ip_is_locked_out_across_different_usernames(client: Client) -> None:
    """Guessing many usernames from one address stops at the IP limit."""
    for index in range(3):
        post_login(client, f"guess{index}", new_password())
    user = UserFactory.create()
    assert TOO_MANY_ATTEMPTS in post_login(client, user.username, DEFAULT_PASSWORD)


def test_other_ip_is_not_locked_out_by_a_username_limit_on_another(
    client: Client,
) -> None:
    """Failures are counted per IP: a fresh address still has its own budget."""
    for index in range(3):
        post_login(client, f"guess{index}", new_password())
    other = Client(REMOTE_ADDR="203.0.113.9")
    user = UserFactory.create()
    response = other.post(
        LOGIN_URL, {"username": user.username, "password": DEFAULT_PASSWORD}
    )
    assert response.status_code == 302


def test_success_clears_the_username_counter(client: Client) -> None:
    """A good sign-in resets that username's failures."""
    user = UserFactory.create()
    for _ in range(4):
        post_login(client, user.username, new_password())
    assert (
        client.post(
            LOGIN_URL, {"username": user.username, "password": DEFAULT_PASSWORD}
        ).status_code
        == 302
    )
    client.logout()
    for _ in range(4):
        assert INVALID_LOGIN in post_login(client, user.username, new_password())


def test_lockout_ends_after_the_window(client: Client, clock) -> None:  # noqa: ANN001  # time-machine traveller has no stub
    """Once the window passes the username may try again."""
    from datetime import timedelta

    user = UserFactory.create()
    for _ in range(5):
        post_login(client, user.username, new_password())
    assert TOO_MANY_ATTEMPTS in post_login(client, user.username, DEFAULT_PASSWORD)
    clock.shift(timedelta(minutes=16))
    response = client.post(
        LOGIN_URL, {"username": user.username, "password": DEFAULT_PASSWORD}
    )
    assert response.status_code == 302


def test_login_is_logged_without_secrets(
    client: Client, caplog: pytest.LogCaptureFixture
) -> None:
    """Sign-in and failure are logged by id and address, never by secret."""
    user = UserFactory.create()
    bad_password = new_password()
    with caplog.at_level(logging.INFO):
        post_login(client, user.username, bad_password)
        client.post(
            LOGIN_URL, {"username": user.username, "password": DEFAULT_PASSWORD}
        )
    text = caplog.text
    assert "Failed sign-in counted" in text
    assert f"Sign-in succeeded: user_id={user.pk}" in text
    assert bad_password not in text
    assert DEFAULT_PASSWORD not in text
    assert user.username not in text


def test_forgot_password_link_depends_on_email_setup(client: Client) -> None:
    """The reset link appears only when email is configured."""
    with override_settings(EMAIL_RESET_ENABLED=False):
        off = client.get(LOGIN_URL).content.decode()
    with override_settings(EMAIL_RESET_ENABLED=True):
        on = client.get(LOGIN_URL).content.decode()
    assert reverse("accounts:password-reset") not in off
    assert "Ask a site admin" in off
    assert reverse("accounts:password-reset") in on


def test_lockout_is_logged_once_with_the_ip_and_without_the_username(
    client: Client, caplog: pytest.LogCaptureFixture
) -> None:
    """The failure that reaches the limit logs one lockout; refusals log too."""
    user = UserFactory.create()
    with caplog.at_level(logging.WARNING):
        for _ in range(5):
            post_login(client, user.username, new_password())
        started = [r for r in caplog.records if "lockout started" in r.getMessage()]
        post_login(client, user.username, DEFAULT_PASSWORD)
    assert len(started) == 1
    assert "scope=username" in started[0].getMessage()
    assert "ip=127.0.0.1" in started[0].getMessage()
    assert "refused while locked out" in caplog.text
    assert user.username not in caplog.text
