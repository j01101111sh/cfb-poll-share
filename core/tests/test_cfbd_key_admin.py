"""Tests for the admin page that manages the CFBD key."""

import pytest
from django.core.cache import caches
from django.test import Client
from django.urls import reverse

from accounts.tests.factories import UserFactory
from core.models import SiteSetting
from core.services import runtime_settings, secret_settings
from stats.services import cfbd_key_check
from stats.services.cfbd_errors import (
    CfbdNotConfiguredError,
    CfbdQuotaExhaustedError,
    CfbdRequestError,
)

pytestmark = pytest.mark.django_db

URL = "admin:core_sitesetting_cfbd_key"
KEY = "CFBD_API_KEY"
SECRET = "abcdefghijklmnop1234"  # nosec B105  # a fake key for tests


@pytest.fixture(autouse=True)
def clean_state(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start with no environment key and an empty cache."""
    monkeypatch.delenv(KEY, raising=False)
    caches["default"].clear()


@pytest.fixture
def admin_client(client: Client) -> Client:
    """Return a client logged in as a superuser."""
    client.force_login(UserFactory.create(superuser=True))
    return client


def test_page_shows_unset_state(admin_client: Client) -> None:
    """With no key the page says so and offers the form but no test button."""
    html = admin_client.get(reverse(URL)).content.decode()
    assert "Not set." in html
    assert 'name="api_key"' in html
    assert "Test key" not in html


def test_saving_a_key_stores_it_encrypted_and_shows_it_masked(
    admin_client: Client,
) -> None:
    """The key is encrypted at rest and only its tail is ever displayed."""
    response = admin_client.post(
        reverse(URL), {"action": "save", "api_key": SECRET}, follow=True
    )
    html = response.content.decode()
    assert SECRET not in html
    assert "1234" in html
    assert "Database" in html
    assert SECRET not in SiteSetting.objects.get(key=KEY).value
    assert 'type="password"' in html
    assert "Test key" in html


def test_blank_key_is_rejected(admin_client: Client) -> None:
    """An empty submission redisplays the form and saves nothing."""
    response = admin_client.post(reverse(URL), {"action": "save", "api_key": ""})
    assert response.status_code == 200
    assert not SiteSetting.objects.exists()


def test_clearing_removes_the_saved_key(admin_client: Client) -> None:
    """The remove button deletes the stored value."""
    secret_settings.set_secret(KEY, SECRET)
    admin_client.post(reverse(URL), {"action": "clear"})
    assert not SiteSetting.objects.exists()


def test_environment_key_is_read_only_with_its_source(
    admin_client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An env key is shown masked, names its source, and cannot be replaced."""
    monkeypatch.setenv(KEY, "env-key-env-key-9999")
    html = admin_client.get(reverse(URL)).content.decode()
    assert "env-key-env-key-9999" not in html
    assert "Environment" in html
    assert 'name="api_key"' not in html
    admin_client.post(reverse(URL), {"action": "save", "api_key": SECRET})
    assert not SiteSetting.objects.exists()


def test_test_button_reports_tier_and_remaining_calls(
    admin_client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A successful check shows the tier and the calls left."""
    secret_settings.set_secret(KEY, SECRET)
    runtime_settings.invalidate_cache()
    monkeypatch.setattr(
        cfbd_key_check,
        "check_key",
        lambda: cfbd_key_check.KeyCheck(tier="Free", remaining_calls=940),
    )
    html = admin_client.post(
        reverse(URL), {"action": "test"}, follow=True
    ).content.decode()
    assert "Tier: Free" in html
    assert "Calls remaining: 940" in html


@pytest.mark.parametrize(
    ("error", "text"),
    [
        (CfbdNotConfiguredError(), "No CFBD key is set"),
        (CfbdRequestError("x", status_code=401), "rejected the key"),
        (CfbdRequestError("x"), "Could not reach CFBD"),
    ],
)
def test_test_button_reports_failures(
    admin_client: Client,
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
    text: str,
) -> None:
    """Failures are explained without exposing details."""

    def fail() -> cfbd_key_check.KeyCheck:
        """Raise the parametrised error."""
        raise error

    monkeypatch.setattr(cfbd_key_check, "check_key", fail)
    html = admin_client.post(
        reverse(URL), {"action": "test"}, follow=True
    ).content.decode()
    assert text in html


def test_test_button_reports_exhausted_quota(
    admin_client: Client, monkeypatch: pytest.MonkeyPatch, frozen_now: object
) -> None:
    """A spent quota says when it resets."""
    from datetime import UTC, datetime

    def fail() -> cfbd_key_check.KeyCheck:
        """Raise a spent-quota error."""
        raise CfbdQuotaExhaustedError(datetime(2027, 1, 1, tzinfo=UTC))

    monkeypatch.setattr(cfbd_key_check, "check_key", fail)
    html = admin_client.post(
        reverse(URL), {"action": "test"}, follow=True
    ).content.decode()
    assert "quota is spent until 2027-01-01" in html


def test_secret_row_is_not_listed_with_ciphertext(admin_client: Client) -> None:
    """The change list hides the secret's row, so ciphertext never shows."""
    secret_settings.set_secret(KEY, SECRET)
    token = SiteSetting.objects.get(key=KEY).value
    html = admin_client.get(
        reverse("admin:core_sitesetting_changelist")
    ).content.decode()
    assert token not in html
    assert reverse(URL) in html


@pytest.mark.parametrize("who", ["anonymous", "member", "staff_without_perms"])
@pytest.mark.parametrize("method", ["get", "post"])
def test_only_authorised_users_reach_the_page(
    client: Client, who: str, method: str
) -> None:
    """Anonymous visitors, members and staff without permissions are kept out."""
    if who == "member":
        client.force_login(UserFactory.create())
    elif who == "staff_without_perms":
        client.force_login(UserFactory.create(staff=True))
    response = getattr(client, method)(
        reverse(URL), {"action": "save", "api_key": SECRET}
    )
    assert response.status_code in {302, 403}
    assert not SiteSetting.objects.exists()
