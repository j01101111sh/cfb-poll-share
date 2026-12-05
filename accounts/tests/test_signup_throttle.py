"""Tests for the per-IP rate limit on open signup."""

import logging
from datetime import timedelta
from typing import Any

import pytest
import time_machine
from django.test import Client
from django.urls import reverse
from pytest_django.fixtures import Settings

from accounts.models import User
from accounts.services.signup_throttle import TOO_MANY_SIGNUPS
from accounts.tests.passwords import new_password
from core.services import runtime_settings

pytestmark = pytest.mark.django_db

SIGNUP_URL = reverse("accounts:signup")


@pytest.fixture(autouse=True)
def open_mode_with_small_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """Open registration, two signups per IP per 60 minutes."""
    monkeypatch.setenv("REGISTRATION_MODE", "open")
    monkeypatch.setenv("SIGNUP_MAX_PER_IP", "2")
    monkeypatch.setenv("SIGNUP_WINDOW_MINUTES", "60")
    runtime_settings.invalidate_cache()


def signup(client: Client, username: str, ip: str = "10.0.0.1") -> Any:  # noqa: ANN401  # test helper returns Django's response
    """Post a valid signup form from ``ip`` and return the response."""
    password = new_password()
    return client.post(
        SIGNUP_URL,
        {
            "username": username,
            "display_name": username,
            "password1": password,
            "password2": password,
        },
        REMOTE_ADDR=ip,
    )


def test_defaults_are_sensible() -> None:
    """Without overrides the limit is 5 signups per hour."""
    from config.runtime_settings import RUNTIME_SETTINGS_BY_KEY

    assert RUNTIME_SETTINGS_BY_KEY["SIGNUP_MAX_PER_IP"].default == 5
    assert RUNTIME_SETTINGS_BY_KEY["SIGNUP_WINDOW_MINUTES"].default == 60


def test_signups_over_the_limit_get_429(
    client: Client,
    clock: time_machine.Traveller,
) -> None:
    """The third signup from one IP in the window is refused and creates nothing."""
    assert signup(client, "one").status_code == 302
    client.logout()
    assert signup(client, "two").status_code == 302
    client.logout()
    response = signup(client, "three")
    assert response.status_code == 429
    assert TOO_MANY_SIGNUPS in response.content.decode()
    assert not User.objects.filter(username="three").exists()


def test_window_reset_allows_signup_again(
    client: Client,
    clock: time_machine.Traveller,
) -> None:
    """Once the window has passed the address may sign up again."""
    for name in ("one", "two"):
        signup(client, name)
        client.logout()
    assert signup(client, "three").status_code == 429
    clock.shift(timedelta(minutes=61))
    assert signup(client, "three").status_code == 302


def test_limit_is_per_ip(
    client: Client,
    clock: time_machine.Traveller,
) -> None:
    """One address being limited does not affect another."""
    for name in ("one", "two"):
        signup(client, name)
        client.logout()
    assert signup(client, "three").status_code == 429
    assert signup(client, "four", ip="10.0.0.2").status_code == 302


def test_invalid_posts_do_not_count(
    client: Client,
    clock: time_machine.Traveller,
) -> None:
    """Form errors never use up the allowance."""
    for _ in range(5):
        bad = client.post(SIGNUP_URL, {"username": "x"}, REMOTE_ADDR="10.0.0.1")
        assert bad.status_code == 200
    assert signup(client, "one").status_code == 302


def test_get_is_never_throttled(
    client: Client,
    clock: time_machine.Traveller,
) -> None:
    """The page itself still loads when the address is limited."""
    for name in ("one", "two"):
        signup(client, name)
        client.logout()
    assert client.get(SIGNUP_URL, REMOTE_ADDR="10.0.0.1").status_code == 200


def test_throttled_request_is_logged_without_the_password(
    client: Client,
    clock: time_machine.Traveller,
    caplog: pytest.LogCaptureFixture,  # time-machine traveller has no stub
) -> None:
    """The log names the IP and never the submitted password."""
    for name in ("one", "two"):
        signup(client, name)
        client.logout()
    password = new_password()
    with caplog.at_level(logging.INFO, logger="accounts.services.signup_throttle"):
        client.post(
            SIGNUP_URL,
            {
                "username": "three",
                "display_name": "three",
                "password1": password,
                "password2": password,
            },
            REMOTE_ADDR="10.0.0.1",
        )
    assert "rate limit reached: ip=10.0.0.1" in caplog.text
    assert password not in caplog.text


def test_forwarded_header_counts_when_proxy_is_trusted(
    client: Client,
    clock: time_machine.Traveller,
    settings: Settings,
) -> None:
    """Behind one trusted proxy the forwarded client address is what counts."""
    settings.TRUSTED_PROXY_HOPS = 1
    for name, forwarded in (("one", "1.1.1.1"), ("two", "1.1.1.1")):
        client.post(
            SIGNUP_URL,
            {
                "username": name,
                "display_name": name,
                "password1": (pw := new_password()),
                "password2": pw,
            },
            REMOTE_ADDR="10.9.9.9",
            HTTP_X_FORWARDED_FOR=forwarded,
        )
        client.logout()
    pw = new_password()
    other = client.post(
        SIGNUP_URL,
        {"username": "three", "display_name": "t", "password1": pw, "password2": pw},
        REMOTE_ADDR="10.9.9.9",
        HTTP_X_FORWARDED_FOR="2.2.2.2",
    )
    assert other.status_code == 302


def test_invite_redemption_is_not_throttled(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The invite page never consults the signup limit."""
    from accounts.views import invite

    assert not hasattr(invite, "is_signup_blocked")
