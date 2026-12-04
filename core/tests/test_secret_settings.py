"""Tests for saving secret runtime settings encrypted, and resolving them."""

import pytest
from django.core.cache import caches
from pytest_django.fixtures import Settings

from core.models import SiteSetting
from core.services import runtime_settings, secret_settings
from core.services.runtime_settings import SettingSource

pytestmark = pytest.mark.django_db

KEY = "CFBD_API_KEY"
SECRET = "abcdefghijklmnop1234"  # nosec B105  # a fake key for tests


@pytest.fixture(autouse=True)
def clean_state(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start with no environment override and an empty cache."""
    monkeypatch.delenv(KEY, raising=False)
    caches["default"].clear()


def test_saved_secret_is_encrypted_at_rest_and_resolves() -> None:
    """The row holds ciphertext, while the resolver returns the plain key."""
    secret_settings.set_secret(KEY, f"  {SECRET} ")
    runtime_settings.invalidate_cache()
    assert SECRET not in SiteSetting.objects.get(key=KEY).value
    resolved = runtime_settings.resolve(KEY)
    assert (resolved.value, resolved.source) == (SECRET, SettingSource.DATABASE)


def test_rotation_replaces_the_value() -> None:
    """Saving again overwrites the single row."""
    secret_settings.set_secret(KEY, "first-key")
    secret_settings.set_secret(KEY, SECRET)
    runtime_settings.invalidate_cache()
    assert SiteSetting.objects.filter(key=KEY).count() == 1
    assert runtime_settings.get_str(KEY) == SECRET


def test_blank_value_is_refused() -> None:
    """An empty key is not saved."""
    with pytest.raises(secret_settings.SecretSettingError):
        secret_settings.set_secret(KEY, "   ")


def test_non_secret_key_is_refused() -> None:
    """Only secret settings use this path."""
    with pytest.raises(secret_settings.SecretSettingError):
        secret_settings.set_secret("SYNC_ENABLED", "true")


def test_environment_blocks_saving(monkeypatch: pytest.MonkeyPatch) -> None:
    """A key set by the environment cannot be saved over."""
    monkeypatch.setenv(KEY, SECRET)
    with pytest.raises(secret_settings.SecretSettingError):
        secret_settings.set_secret(KEY, "other-key")
    assert not SiteSetting.objects.exists()


def test_clear_removes_the_row() -> None:
    """Clearing returns the setting to unset."""
    secret_settings.set_secret(KEY, SECRET)
    secret_settings.clear_secret(KEY)
    runtime_settings.invalidate_cache()
    assert runtime_settings.get_str(KEY) == ""


def test_stored_state_is_masked_and_names_the_source(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The state never contains the full key; env wins as the source."""
    assert secret_settings.stored_state(KEY) == (None, "")
    secret_settings.set_secret(KEY, SECRET)
    runtime_settings.invalidate_cache()
    source, masked = secret_settings.stored_state(KEY)
    assert source is SettingSource.DATABASE
    assert SECRET not in masked
    assert masked.endswith("1234")
    monkeypatch.setenv(KEY, "env-key-env-key-9999")
    assert secret_settings.stored_state(KEY)[0] is SettingSource.ENVIRONMENT


def test_undecryptable_value_is_ignored_and_reported(settings: Settings) -> None:
    """After the encryption key changes, the saved key reads as unset."""
    secret_settings.set_secret(KEY, SECRET)
    settings.FIELD_ENCRYPTION_KEY = "Zm9vYmFyZm9vYmFyZm9vYmFyZm9vYmFyZm9vYmFyMTI="
    runtime_settings.invalidate_cache()
    assert runtime_settings.get_str(KEY) == ""
    source, message = secret_settings.stored_state(KEY)
    assert source is None
    assert "cannot be decrypted" in message
