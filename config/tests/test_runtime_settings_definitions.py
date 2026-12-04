"""Tests for the runtime setting definitions and their environment variables."""

import pytest
from django.core.exceptions import ImproperlyConfigured

from config.env import Env
from config.env import env as project_env
from config.runtime_settings import (
    RUNTIME_SETTINGS,
    RUNTIME_SETTINGS_BY_KEY,
    register_runtime_settings,
)


def test_every_runtime_setting_is_registered_for_the_reference() -> None:
    """Each key is a documented environment variable in the project registry."""
    registered = {var.name: var for var in project_env.variables}
    for setting in RUNTIME_SETTINGS:
        assert setting.key in registered
        assert registered[setting.key].secret is setting.secret


def test_keys_are_unique_and_issue_keys_exist() -> None:
    """The keys the plan relies on exist exactly once."""
    keys = [setting.key for setting in RUNTIME_SETTINGS]
    assert len(keys) == len(set(keys))
    assert {
        "CFBD_API_KEY",
        "REGISTRATION_MODE",
        "INSTANCE_PROFILE",
        "PREDICTIVE_LEADERBOARD_MIN_GRADED",
    } <= set(keys)


def test_every_default_is_valid_for_its_own_setting() -> None:
    """Defaults, including profile defaults, parse under the setting's rules."""
    for setting in RUNTIME_SETTINGS:
        for value in (setting.default, *setting.profile_defaults.values()):
            assert setting.parse(setting.serialize(value)) == value


def test_choice_values_are_case_insensitive() -> None:
    """``Public`` and ``PUBLIC`` both mean ``public``."""
    assert RUNTIME_SETTINGS_BY_KEY["INSTANCE_PROFILE"].parse(" Public ") == "public"


def test_invalid_environment_value_fails_registration() -> None:
    """A bad value stops startup and names the variable."""
    reader = Env({"REGISTRATION_MODE": "sometimes"})
    with pytest.raises(ImproperlyConfigured, match="REGISTRATION_MODE"):
        register_runtime_settings(reader)


def test_valid_environment_registers_without_error() -> None:
    """Valid values register cleanly, and unset ones are fine."""
    reader = Env({"SYNC_ENABLED": "off", "INSTANCE_PROFILE": "public"})
    register_runtime_settings(reader)
    assert reader.override("SYNC_ENABLED") is False
    assert reader.override("REGISTRATION_MODE") is None


def test_override_rereads_the_environment() -> None:
    """``override`` sees changes made after registration."""
    environ = {"SYNC_STATUS_INTERVAL_MINUTES": "20"}
    reader = Env(environ)
    register_runtime_settings(reader)
    environ["SYNC_STATUS_INTERVAL_MINUTES"] = "40"
    assert reader.override("SYNC_STATUS_INTERVAL_MINUTES") == 40


def test_override_reports_a_bad_value_that_appears_later() -> None:
    """A value that becomes invalid after startup raises a clear error."""
    environ: dict[str, str] = {}
    reader = Env(environ)
    register_runtime_settings(reader)
    environ["SYNC_STATUS_INTERVAL_MINUTES"] = "0"
    with pytest.raises(ImproperlyConfigured, match="SYNC_STATUS_INTERVAL_MINUTES"):
        reader.override("SYNC_STATUS_INTERVAL_MINUTES")


def test_override_of_an_unregistered_name_is_an_error() -> None:
    """Only variables registered with ``get_override`` can be re-read."""
    with pytest.raises(KeyError):
        Env({}).override("NOPE")


def test_secret_override_is_masked_from_logs() -> None:
    """The CFBD key counts as a secret value for log redaction."""
    reader = Env({"CFBD_API_KEY": "abcdef123456"})
    register_runtime_settings(reader)
    assert reader.secret_values() == ["abcdef123456"]


@pytest.mark.parametrize(
    ("key", "value"),
    [("SYNC_WEEKLY_WEEKDAY", "7"), ("SYNC_WEEKLY_HOUR_UTC", "24")],
)
def test_out_of_range_schedule_values_are_rejected(key: str, value: str) -> None:
    """The weekday and hour settings refuse values past their maximum."""
    reader = Env({key: value})
    with pytest.raises(ImproperlyConfigured, match=key):
        register_runtime_settings(reader)


@pytest.mark.parametrize(
    ("key", "value", "expected"),
    [("SYNC_WEEKLY_WEEKDAY", "0", 0), ("SYNC_WEEKLY_HOUR_UTC", "23", 23)],
)
def test_schedule_bounds_are_inclusive(key: str, value: str, expected: int) -> None:
    """Both ends of the weekday and hour ranges are valid."""
    reader = Env({key: value})
    register_runtime_settings(reader)
    assert reader.override(key) == expected
