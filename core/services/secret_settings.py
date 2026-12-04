"""Set, rotate and clear secret runtime settings stored encrypted in the database."""

import logging

from config.runtime_settings import RUNTIME_SETTINGS_BY_KEY
from core.models import SiteSetting
from core.services import runtime_settings, secret_values
from core.services.runtime_settings import SettingSource

logger = logging.getLogger(__name__)


class SecretSettingError(Exception):
    """Raised when a secret cannot be saved, with a message safe to show."""


def _require_secret(key: str) -> None:
    """Check that ``key`` is a runtime setting marked secret."""
    setting = RUNTIME_SETTINGS_BY_KEY.get(key)
    if setting is None or not setting.secret:
        raise SecretSettingError(f"{key} is not a secret runtime setting")


def set_secret(key: str, plaintext: str) -> None:
    """Encrypt ``plaintext`` and save it as the value of ``key``.

    Raises:
        SecretSettingError: If ``key`` is not secret, the value is blank, or the
            environment sets it (the environment would win, so a save is moot).
    """
    _require_secret(key)
    value = plaintext.strip()
    if not value:
        raise SecretSettingError("Enter a value.")
    if runtime_settings.resolve(key).read_only:
        raise SecretSettingError(f"{key} is set by the environment.")
    SiteSetting.objects.update_or_create(
        key=key, defaults={"value": secret_values.encrypt(value)}
    )
    runtime_settings.invalidate_cache()
    logger.info("Secret runtime setting %s was saved", key)


def clear_secret(key: str) -> None:
    """Remove the saved value of ``key``; the environment is untouched."""
    _require_secret(key)
    SiteSetting.objects.filter(key=key).delete()
    runtime_settings.invalidate_cache()
    logger.info("Secret runtime setting %s was cleared", key)


def stored_state(key: str) -> tuple[SettingSource | None, str]:
    """Return where the effective secret comes from and its masked display form.

    The source is ``None`` when nothing is set. The mask is empty if unset, and
    a notice if a saved value can no longer be decrypted.
    """
    _require_secret(key)
    resolved = runtime_settings.resolve(key)
    value = str(resolved.value)
    if value:
        return resolved.source, secret_values.mask(value)
    if SiteSetting.objects.filter(key=key).exists():
        return None, "Saved value cannot be decrypted; enter the key again."
    return None, ""
