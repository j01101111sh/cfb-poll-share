"""Tests for the page where a reset link is used."""

import logging
from datetime import timedelta

import pytest
from django.test import Client
from django.urls import reverse

from accounts.models import User
from accounts.services.reset_links import issue_reset_link
from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from accounts.tests.passwords import new_password

pytestmark = pytest.mark.django_db


def make_link(user: User) -> tuple[str, str]:
    """Issue a link and return its token and page URL."""
    issued = issue_reset_link(user)
    token = issued.url.rstrip("/").rsplit("/", 1)[1]
    return token, reverse("accounts:reset-confirm", kwargs={"token": token})


def test_valid_link_shows_the_form_without_spending_it(client: Client) -> None:
    """Opening the page, even twice, does not use the link up."""
    _, url = make_link(UserFactory.create())
    for _ in range(2):
        response = client.get(url)
        assert response.status_code == 200
        assert 'autocomplete="new-password"' in response.content.decode()


def test_setting_a_password_works_once_then_signs_in(client: Client) -> None:
    """The new password works, the old one does not, and the link is spent."""
    user = UserFactory.create()
    _, url = make_link(user)
    new = new_password()
    response = client.post(url, {"new_password1": new, "new_password2": new})
    assert response.status_code == 302
    assert response["Location"] == reverse("accounts:login")
    user.refresh_from_db()
    assert user.check_password(new)
    assert not user.check_password(DEFAULT_PASSWORD)
    # Spent: a second post and a plain visit both fail.
    again = client.post(url, {"new_password1": new, "new_password2": new})
    assert again.status_code == 404
    assert client.get(url).status_code == 404
    assert client.login(username=user.username, password=new)


def test_mismatched_passwords_keep_the_link_usable(client: Client) -> None:
    """A form error does not burn the link."""
    user = UserFactory.create()
    _, url = make_link(user)
    response = client.post(
        url, {"new_password1": new_password(), "new_password2": new_password()}
    )
    assert response.status_code == 200
    assert client.get(url).status_code == 200
    assert User.objects.get(pk=user.pk).check_password(DEFAULT_PASSWORD)


def test_weak_password_is_rejected(client: Client) -> None:
    """Validators apply to reset links too."""
    user = UserFactory.create()
    _, url = make_link(user)
    response = client.post(url, {"new_password1": "1234", "new_password2": "1234"})
    assert response.status_code == 200
    assert User.objects.get(pk=user.pk).check_password(DEFAULT_PASSWORD)


@pytest.mark.parametrize("token", ["nope", "x" * 43])
def test_unknown_token_gets_the_invalid_page(client: Client, token: str) -> None:
    """A made-up token shows the generic page with a 404."""
    response = client.get(reverse("accounts:reset-confirm", kwargs={"token": token}))
    assert response.status_code == 404
    assert "no longer works" in response.content.decode()


def test_expired_link_looks_like_an_unknown_one(client: Client, clock) -> None:  # noqa: ANN001  # time-machine traveller has no stub
    """Expiry cannot be told apart from a bad token."""
    _, url = make_link(UserFactory.create())
    clock.shift(timedelta(hours=24, seconds=1))
    response = client.get(url)
    assert response.status_code == 404
    assert "no longer works" in response.content.decode()


def test_reset_signs_out_existing_sessions(client: Client) -> None:
    """A stolen session dies when the password changes."""
    user = UserFactory.create()
    thief = Client()
    thief.force_login(user)
    _, url = make_link(user)
    new = new_password()
    client.post(url, {"new_password1": new, "new_password2": new})
    assert thief.get(reverse("accounts:password-change")).status_code == 302


def test_token_never_appears_in_the_log(
    client: Client, caplog: pytest.LogCaptureFixture
) -> None:
    """Issuing and using a link logs ids only."""
    user = UserFactory.create()
    with caplog.at_level(logging.DEBUG):
        token, url = make_link(user)
        new = new_password()
        client.post(url, {"new_password1": new, "new_password2": new})
    assert token not in caplog.text
    assert new not in caplog.text
    assert "Password reset link used" in caplog.text
