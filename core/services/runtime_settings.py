"""Resolve runtime settings: environment, then database, then default.

Each setting in ``config.runtime_settings`` resolves in this order:

1. its environment variable, which also makes it read-only in the admin;
2. the ``SiteSetting`` row an admin saved;
3. the default for the instance profile (``INSTANCE_PROFILE``), else the
   setting's plain default.

Saved rows are cached in Redis as one entry that is dropped whenever a row is
saved or deleted. Bulk writes (``QuerySet.update``, ``bulk_create``) skip the
signals, so use ``invalidate_cache`` after one; the entry also expires on its
own after ``CACHE_TIMEOUT_SECONDS``.
"""

import logging
from dataclasses import dataclass
from enum import StrEnum
from typing import cast

from django.core.cache import caches
from django.db import transaction
from django.db.models.signals import post_delete, post_save
from redis.exceptions import RedisError

from config.env import env
from config.runtime_settings import (
    DEFAULT_PROFILE,
    PROFILE_KEY,
    RUNTIME_SETTINGS,
    RUNTIME_SETTINGS_BY_KEY,
    RuntimeSetting,
    SettingValue,
)
from core.models import SiteSetting
from core.services import secret_values

logger = logging.getLogger(__name__)

CACHE_KEY = "runtime_settings:database"
# A safety net only: saves invalidate the entry straight away.
CACHE_TIMEOUT_SECONDS = 3600


class SettingSource(StrEnum):
    """Where the effective value of a setting came from."""

    ENVIRONMENT = "environment"
    DATABASE = "database"
    PROFILE_DEFAULT = "profile default"
    DEFAULT = "default"


class UnknownSettingError(KeyError):
    """Raised for a key that is not a runtime setting."""


@dataclass(frozen=True, slots=True)
class ResolvedSetting:
    """The effective value of a setting and where it came from."""

    setting: RuntimeSetting
    value: SettingValue
    source: SettingSource

    @property
    def read_only(self) -> bool:
        """Whether the environment sets the value, so the admin cannot."""
        return self.source is SettingSource.ENVIRONMENT


def invalidate_cache() -> None:
    """Drop the cached database values so the next read loads them again."""
    try:
        caches["default"].delete(CACHE_KEY)
    except RedisError:
        # Entries expire on their own, so a failed delete only delays the change.
        logger.warning("Could not invalidate the runtime settings cache", exc_info=True)


def _load_database_values() -> dict[str, str]:
    """Return every saved row as ``{key: raw value}``, reading the cache first."""
    cache = caches["default"]
    try:
        cached: object = cache.get(CACHE_KEY)
    except RedisError:
        logger.warning("Could not read the runtime settings cache", exc_info=True)
        cached = None
    if isinstance(cached, dict):
        return cast("dict[str, str]", cached)
    values: dict[str, str] = dict(SiteSetting.objects.values_list("key", "value"))
    try:
        cache.set(CACHE_KEY, values, CACHE_TIMEOUT_SECONDS)
    except RedisError:
        logger.warning("Could not write the runtime settings cache", exc_info=True)
    return values


def _definition(key: str) -> RuntimeSetting:
    """Return the definition of ``key``.

    Raises:
        UnknownSettingError: If ``key`` is not a runtime setting.
    """
    try:
        return RUNTIME_SETTINGS_BY_KEY[key]
    except KeyError:
        raise UnknownSettingError(key) from None


def _resolve(
    setting: RuntimeSetting, stored: dict[str, str], profile: str
) -> ResolvedSetting:
    """Apply the precedence to one setting, given the saved rows and profile."""
    from_env = env.override(setting.key)
    if from_env is not None:
        # Parsed by the registered parser, so it already has the right type.
        return ResolvedSetting(setting, _as_value(from_env), SettingSource.ENVIRONMENT)
    raw = stored.get(setting.key)
    if raw is not None and setting.secret:
        raw = _decrypt(setting, raw)
    if raw is not None:
        try:
            return ResolvedSetting(setting, setting.parse(raw), SettingSource.DATABASE)
        except ValueError:
            # Rows are validated on save, so this means a hand-edited row or a
            # setting whose rules changed. Fall back rather than break pages.
            logger.warning(
                "Ignoring invalid saved value for runtime setting %s", setting.key
            )
    source = (
        SettingSource.PROFILE_DEFAULT
        if profile in setting.profile_defaults
        else SettingSource.DEFAULT
    )
    return ResolvedSetting(setting, setting.default_for(profile), source)


def _decrypt(setting: RuntimeSetting, token: str) -> str | None:
    """Decrypt a saved secret, or return ``None`` if the key no longer fits it."""
    try:
        return secret_values.decrypt(token)
    except secret_values.SecretDecryptionError:
        logger.warning(
            "Ignoring saved runtime setting %s: it cannot be decrypted with "
            "FIELD_ENCRYPTION_KEY",
            setting.key,
        )
        return None


def _as_value(value: object) -> SettingValue:
    """Narrow a parsed environment value to the setting value types."""
    if isinstance(value, bool | int | str):
        return value
    raise TypeError(f"Unexpected runtime setting value {value!r}")


def _profile(stored: dict[str, str]) -> str:
    """Return the instance profile, which itself resolves env, database, default."""
    resolved = _resolve(_definition(PROFILE_KEY), stored, DEFAULT_PROFILE)
    return str(resolved.value)


def resolve(key: str) -> ResolvedSetting:
    """Return the effective value of ``key`` and its source.

    Raises:
        UnknownSettingError: If ``key`` is not a runtime setting.
    """
    setting = _definition(key)
    stored = _load_database_values()
    return _resolve(setting, stored, _profile(stored))


def resolve_all() -> list[ResolvedSetting]:
    """Return every runtime setting, resolved against one read of the database."""
    stored = _load_database_values()
    profile = _profile(stored)
    return [_resolve(setting, stored, profile) for setting in RUNTIME_SETTINGS]


def get_str(key: str) -> str:
    """Return the effective value of a text or choice setting."""
    value = resolve(key).value
    if not isinstance(value, str):
        raise TypeError(f"{key} is not a text setting")
    return value


def get_int(key: str) -> int:
    """Return the effective value of an integer setting."""
    value = resolve(key).value
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{key} is not an integer setting")
    return value


def get_bool(key: str) -> bool:
    """Return the effective value of a boolean setting."""
    value = resolve(key).value
    if not isinstance(value, bool):
        raise TypeError(f"{key} is not a boolean setting")
    return value


def _invalidate_after_commit(sender: object, **kwargs: object) -> None:
    """Drop the cache once a row change commits.

    Waiting for the commit stops a concurrent reader from caching the old rows
    after the cache was already cleared.
    """
    transaction.on_commit(invalidate_cache)


def connect_signals() -> None:
    """Invalidate the cache whenever a ``SiteSetting`` is saved or deleted."""
    post_save.connect(
        _invalidate_after_commit,
        sender=SiteSetting,
        dispatch_uid="core.runtime_settings.invalidate_on_save",
    )
    post_delete.connect(
        _invalidate_after_commit,
        sender=SiteSetting,
        dispatch_uid="core.runtime_settings.invalidate_on_delete",
    )
