"""Tests for sign-out."""

import logging

import pytest
from django.contrib.auth import SESSION_KEY
from django.test import Client
from django.urls import reverse

from accounts.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

LOGOUT_URL = reverse("accounts:logout")


def test_post_signs_out_and_redirects_to_login(client: Client) -> None:
    """POST ends the session and lands on the sign-in page."""
    client.force_login(UserFactory.create())
    response = client.post(LOGOUT_URL)
    assert response.status_code == 302
    assert response["Location"] == reverse("accounts:login")
    assert SESSION_KEY not in client.session


def test_get_does_not_sign_out(client: Client) -> None:
    """A link or prefetch cannot sign anyone out."""
    client.force_login(UserFactory.create())
    assert client.get(LOGOUT_URL).status_code == 405
    assert SESSION_KEY in client.session


def test_anonymous_post_is_harmless(client: Client) -> None:
    """Signing out while signed out just redirects."""
    assert client.post(LOGOUT_URL).status_code == 302


def test_sign_out_is_logged(client: Client, caplog: pytest.LogCaptureFixture) -> None:
    """The log line names the user id."""
    user = UserFactory.create()
    client.force_login(user)
    with caplog.at_level(logging.INFO):
        client.post(LOGOUT_URL)
    assert f"Sign-out: user_id={user.pk}" in caplog.text


def test_confirmation_toast_shows_on_the_next_page(client: Client) -> None:
    """The sign-in page greets the redirect with a toast."""
    client.force_login(UserFactory.create())
    response = client.post(LOGOUT_URL, follow=True)
    assert "You are signed out." in response.content.decode()
