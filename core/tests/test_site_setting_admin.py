"""Tests for the runtime settings admin: sources shown, env keys read-only."""

from collections.abc import Generator

import pytest
from django.contrib import admin
from django.core.cache import caches
from django.test import Client
from django.urls import reverse

from accounts.tests.factories import UserFactory
from config.runtime_settings import RUNTIME_SETTINGS
from core.admin import SiteSettingAdmin
from core.models import SiteSetting
from core.tests.factories import SiteSettingFactory

pytestmark = pytest.mark.django_db

CHANGELIST = "admin:core_sitesetting_changelist"


@pytest.fixture(autouse=True)
def clean_state(monkeypatch: pytest.MonkeyPatch) -> Generator[None]:
    """Start with no runtime environment variables and an empty cache."""
    for setting in RUNTIME_SETTINGS:
        monkeypatch.delenv(setting.key, raising=False)
    caches["default"].clear()
    yield
    caches["default"].clear()


@pytest.fixture
def admin_client(client: Client) -> Client:
    """Return a client logged in as a superuser."""
    client.force_login(UserFactory.create(superuser=True))
    return client


def test_model_is_registered_with_the_project_admin() -> None:
    """``SiteSetting`` uses ``SiteSettingAdmin``."""
    model_admin = admin.site.get_model_admin(SiteSetting)
    assert isinstance(model_admin, SiteSettingAdmin)


def test_changelist_shows_every_setting_with_its_source(admin_client: Client) -> None:
    """The table lists each key, its effective value and where it came from."""
    response = admin_client.get(reverse(CHANGELIST))
    assert response.status_code == 200
    html = response.content.decode()
    for setting in RUNTIME_SETTINGS:
        assert setting.key in html
    assert "Default" in html
    assert "Profile default" in html


def test_changelist_marks_environment_values_read_only(
    admin_client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A setting taken from the environment says so."""
    monkeypatch.setenv("REGISTRATION_MODE", "disabled")
    html = admin_client.get(reverse(CHANGELIST)).content.decode()
    assert "Environment" in html
    assert "read-only here" in html


def test_changelist_never_shows_a_secret(
    admin_client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The CFBD key is masked in the table."""
    monkeypatch.setenv("CFBD_API_KEY", "super-secret-key-1234")
    response = admin_client.get(reverse(CHANGELIST))
    assert b"super-secret-key-1234" not in response.content
    assert b"(set)" in response.content


def test_changelist_shows_unset_secret(admin_client: Client) -> None:
    """An unset CFBD key reads as not set."""
    assert b"(not set)" in admin_client.get(reverse(CHANGELIST)).content


def test_source_column_for_a_saved_row(admin_client: Client) -> None:
    """A saved row's list entry names its source."""
    SiteSettingFactory.create(key="SYNC_ENABLED", value="false")
    html = admin_client.get(reverse(CHANGELIST)).content.decode()
    assert "database" in html


def test_add_form_offers_only_editable_keys(
    admin_client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Secrets and keys set by the environment cannot be added."""
    monkeypatch.setenv("REGISTRATION_MODE", "open")
    html = admin_client.get(reverse("admin:core_sitesetting_add")).content.decode()
    assert 'value="SYNC_ENABLED"' in html
    assert 'value="CFBD_API_KEY"' not in html
    assert 'value="REGISTRATION_MODE"' not in html


def test_adding_a_setting_saves_it(admin_client: Client) -> None:
    """A valid value saves and then resolves."""
    response = admin_client.post(
        reverse("admin:core_sitesetting_add"),
        {"key": "SYNC_STATUS_INTERVAL_MINUTES", "value": "15"},
    )
    assert response.status_code == 302
    assert SiteSetting.objects.get().value == "15"


def test_adding_an_invalid_value_is_refused(admin_client: Client) -> None:
    """The model's validation applies in the admin."""
    response = admin_client.post(
        reverse("admin:core_sitesetting_add"),
        {"key": "SYNC_STATUS_INTERVAL_MINUTES", "value": "never"},
    )
    assert response.status_code == 200
    assert not SiteSetting.objects.exists()


def test_row_set_by_environment_cannot_be_changed(
    admin_client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Posting a change for a key the environment sets is refused."""
    row = SiteSettingFactory.create(key="REGISTRATION_MODE", value="open")
    monkeypatch.setenv("REGISTRATION_MODE", "disabled")
    url = reverse("admin:core_sitesetting_change", args=[row.pk])
    assert (
        admin_client.post(url, {"key": row.key, "value": "invite_only"}).status_code
        == 403
    )
    row.refresh_from_db()
    assert row.value == "open"


def test_row_set_by_environment_shows_read_only_form(
    admin_client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The change page for an env-set key has no input for the value."""
    row = SiteSettingFactory.create(key="REGISTRATION_MODE", value="open")
    monkeypatch.setenv("REGISTRATION_MODE", "disabled")
    response = admin_client.get(reverse("admin:core_sitesetting_change", args=[row.pk]))
    assert response.status_code == 200
    assert b'name="value"' not in response.content


def test_existing_row_keeps_its_key(admin_client: Client) -> None:
    """The key of a saved row is read-only, so only its value is edited."""
    row = SiteSettingFactory.create(key="SYNC_ENABLED", value="true")
    url = reverse("admin:core_sitesetting_change", args=[row.pk])
    response = admin_client.post(url, {"key": "REGISTRATION_MODE", "value": "false"})
    assert response.status_code == 302
    row.refresh_from_db()
    assert (row.key, row.value) == ("SYNC_ENABLED", "false")


def test_rows_for_removed_keys_are_hidden(admin_client: Client) -> None:
    """A leftover row for a key that no longer exists does not break the list."""
    SiteSetting.objects.create(key="OLD_KEY", value="x")
    assert admin_client.get(reverse(CHANGELIST)).status_code == 200


@pytest.mark.parametrize("who", ["anonymous", "member", "staff_without_perms"])
def test_only_authorised_users_reach_the_admin(client: Client, who: str) -> None:
    """Anonymous visitors, members and staff without permissions are kept out."""
    if who == "member":
        client.force_login(UserFactory.create())
    elif who == "staff_without_perms":
        client.force_login(UserFactory.create(staff=True))
    response = client.get(reverse(CHANGELIST))
    assert response.status_code in {302, 403}
    assert b"REGISTRATION_MODE" not in response.content


def test_every_editable_setting_links_to_a_form(admin_client: Client) -> None:
    """Settings with no saved row link to the add form with key and value filled."""
    html = admin_client.get(reverse(CHANGELIST)).content.decode()
    add = reverse("admin:core_sitesetting_add")
    assert f"{add}?key=SYNC_ENABLED&amp;value=" in html
    assert reverse("admin:core_sitesetting_cfbd_key") in html


def test_saved_setting_links_to_its_change_page(admin_client: Client) -> None:
    """A setting with a saved row links to that row."""
    row = SiteSettingFactory.create(key="SYNC_ENABLED", value="false")
    html = admin_client.get(reverse(CHANGELIST)).content.decode()
    assert reverse("admin:core_sitesetting_change", args=[row.pk]) in html


def test_environment_setting_has_no_change_link(
    admin_client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A setting the environment sets offers no way to change it."""
    monkeypatch.setenv("REGISTRATION_MODE", "open")
    html = admin_client.get(reverse(CHANGELIST)).content.decode()
    assert "?key=REGISTRATION_MODE" not in html


def test_unsaved_default_setting_can_be_added_from_the_link(
    admin_client: Client,
) -> None:
    """The prefilled add form saves a setting that had only its default (#734)."""
    url = reverse("admin:core_sitesetting_add")
    form = admin_client.get(f"{url}?key=SYNC_STATUS_INTERVAL_MINUTES&value=30")
    html = form.content.decode()
    assert 'value="SYNC_STATUS_INTERVAL_MINUTES" selected' in html
    assert "30</textarea>" in html
    response = admin_client.post(
        url, {"key": "SYNC_STATUS_INTERVAL_MINUTES", "value": "20"}
    )
    assert response.status_code == 302
    assert SiteSetting.objects.get().value == "20"
