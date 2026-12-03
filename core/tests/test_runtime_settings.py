"""Tests for resolving runtime settings: environment, database, then default."""

from collections.abc import Callable, Generator

import pytest
from django.core.cache import caches
from django.db import connection
from django.test.utils import CaptureQueriesContext
from pytest_django.fixtures import DjangoCaptureOnCommitCallbacks
from redis.exceptions import RedisError

from config.runtime_settings import RUNTIME_SETTINGS
from core.models import SiteSetting
from core.services import runtime_settings
from core.services.runtime_settings import SettingSource, UnknownSettingError
from core.tests.factories import SiteSettingFactory

pytestmark = pytest.mark.django_db

MIN_GRADED = "PREDICTIVE_LEADERBOARD_MIN_GRADED"


@pytest.fixture(autouse=True)
def clean_state(monkeypatch: pytest.MonkeyPatch) -> Generator[None]:
    """Start each test with no runtime environment variables and an empty cache."""
    for setting in RUNTIME_SETTINGS:
        monkeypatch.delenv(setting.key, raising=False)
    caches["default"].clear()
    yield
    caches["default"].clear()


def save(key: str, value: str) -> SiteSetting:
    """Save a database value for ``key``.

    Tests run inside a transaction that never commits, so the on-commit cache
    invalidation does not fire; clear the cache by hand. The tests that cover
    invalidation use ``django_capture_on_commit_callbacks`` instead.
    """
    row = SiteSettingFactory.create(key=key, value=value)
    caches["default"].clear()
    return row


def test_defaults_apply_when_nothing_is_set() -> None:
    """With no env and no row, the plain default is used."""
    resolved = runtime_settings.resolve("REGISTRATION_MODE")
    assert resolved.value == "invite_only"
    assert resolved.source is SettingSource.DEFAULT


def test_database_beats_default() -> None:
    """A saved row replaces the default."""
    save("REGISTRATION_MODE", "open")
    resolved = runtime_settings.resolve("REGISTRATION_MODE")
    assert resolved.value == "open"
    assert resolved.source is SettingSource.DATABASE


def test_environment_beats_database(monkeypatch: pytest.MonkeyPatch) -> None:
    """An environment variable wins over a saved row and is read-only."""
    save("REGISTRATION_MODE", "open")
    monkeypatch.setenv("REGISTRATION_MODE", "disabled")
    resolved = runtime_settings.resolve("REGISTRATION_MODE")
    assert resolved.value == "disabled"
    assert resolved.source is SettingSource.ENVIRONMENT
    assert resolved.read_only


def test_environment_beats_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """An environment variable wins over the default when no row exists."""
    monkeypatch.setenv("SYNC_STATUS_INTERVAL_MINUTES", "45")
    assert runtime_settings.get_int("SYNC_STATUS_INTERVAL_MINUTES") == 45


def test_empty_environment_variable_counts_as_unset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A blank variable, as in ``.env.example``, leaves the setting to the admin."""
    save("SYNC_STATUS_INTERVAL_MINUTES", "10")
    monkeypatch.setenv("SYNC_STATUS_INTERVAL_MINUTES", "")
    resolved = runtime_settings.resolve("SYNC_STATUS_INTERVAL_MINUTES")
    assert resolved.value == 10
    assert resolved.source is SettingSource.DATABASE


@pytest.mark.parametrize(("profile", "expected"), [("friends", 10), ("public", 25)])
def test_profile_sets_the_default_threshold(
    monkeypatch: pytest.MonkeyPatch, profile: str, expected: int
) -> None:
    """The graded-game threshold default follows the instance profile."""
    monkeypatch.setenv("INSTANCE_PROFILE", profile)
    resolved = runtime_settings.resolve(MIN_GRADED)
    assert resolved.value == expected
    assert resolved.source is SettingSource.PROFILE_DEFAULT


def test_friends_threshold_is_lower_than_public() -> None:
    """The friends default is lower than the public default."""
    friends = next(s for s in RUNTIME_SETTINGS if s.key == MIN_GRADED).default_for(
        "friends"
    )
    public = next(s for s in RUNTIME_SETTINGS if s.key == MIN_GRADED).default_for(
        "public"
    )
    assert isinstance(friends, int)
    assert isinstance(public, int)
    assert friends < public


def test_profile_comes_from_the_database_when_env_is_unset() -> None:
    """INSTANCE_PROFILE resolves like any key, and then picks other defaults."""
    save("INSTANCE_PROFILE", "public")
    assert runtime_settings.get_str("INSTANCE_PROFILE") == "public"
    assert runtime_settings.get_int(MIN_GRADED) == 25


def test_profile_defaults_to_friends() -> None:
    """With nothing set the instance runs as the friends profile."""
    assert runtime_settings.get_str("INSTANCE_PROFILE") == "friends"
    assert runtime_settings.get_int(MIN_GRADED) == 10


def test_database_beats_profile_default() -> None:
    """A saved threshold wins over the profile's default."""
    save(MIN_GRADED, "7")
    resolved = runtime_settings.resolve(MIN_GRADED)
    assert resolved.value == 7
    assert resolved.source is SettingSource.DATABASE


def test_environment_beats_profile_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """An environment threshold wins over the profile's default."""
    monkeypatch.setenv("INSTANCE_PROFILE", "public")
    monkeypatch.setenv(MIN_GRADED, "3")
    assert runtime_settings.get_int(MIN_GRADED) == 3


def test_cfbd_key_resolves_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """The CFBD key resolves from the environment, which is how it is set today."""
    assert runtime_settings.get_str("CFBD_API_KEY") == ""
    monkeypatch.setenv("CFBD_API_KEY", "  abc123def456  ")
    assert runtime_settings.get_str("CFBD_API_KEY") == "abc123def456"


def test_cfbd_key_resolves_from_database_when_env_is_unset() -> None:
    """A stored key is used while the variable is unset (E12-02 will encrypt it)."""
    SiteSetting.objects.create(key="CFBD_API_KEY", value="stored-key-value")
    resolved = runtime_settings.resolve("CFBD_API_KEY")
    assert resolved.value == "stored-key-value"
    assert resolved.source is SettingSource.DATABASE


def test_boolean_values_round_trip() -> None:
    """Booleans are stored as text and come back as booleans."""
    assert runtime_settings.get_bool("SYNC_ENABLED") is True
    save("SYNC_ENABLED", "false")
    assert runtime_settings.get_bool("SYNC_ENABLED") is False


def test_invalid_database_value_falls_back_to_default(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A hand-edited bad row is ignored with a warning instead of breaking pages."""
    SiteSetting.objects.create(key="REGISTRATION_MODE", value="whenever")
    with caplog.at_level("WARNING"):
        resolved = runtime_settings.resolve("REGISTRATION_MODE")
    assert resolved.value == "invite_only"
    assert resolved.source is SettingSource.DEFAULT
    assert "REGISTRATION_MODE" in caplog.text


def test_unknown_key_raises() -> None:
    """Asking for a key that is not a runtime setting is an error."""
    with pytest.raises(UnknownSettingError):
        runtime_settings.resolve("NOT_A_SETTING")


@pytest.mark.parametrize(
    ("getter", "key"),
    [
        (runtime_settings.get_int, "REGISTRATION_MODE"),
        (runtime_settings.get_int, "SYNC_ENABLED"),
        (runtime_settings.get_bool, "REGISTRATION_MODE"),
        (runtime_settings.get_str, "SYNC_STATUS_INTERVAL_MINUTES"),
    ],
)
def test_accessor_rejects_a_key_of_another_type(
    getter: Callable[[str], object], key: str
) -> None:
    """Each typed accessor refuses keys of a different type."""
    with pytest.raises(TypeError):
        getter(key)


def test_resolve_all_covers_every_setting() -> None:
    """The admin table gets one resolved entry per defined setting."""
    keys = [item.setting.key for item in runtime_settings.resolve_all()]
    assert keys == [setting.key for setting in RUNTIME_SETTINGS]


def test_database_is_read_once_then_cached() -> None:
    """The second read comes from the cache without a query."""
    save("SYNC_ENABLED", "false")
    runtime_settings.resolve("SYNC_ENABLED")
    with CaptureQueriesContext(connection) as queries:
        assert runtime_settings.get_bool("SYNC_ENABLED") is False
    assert len(queries) == 0


def test_saving_invalidates_the_cache(
    django_capture_on_commit_callbacks: DjangoCaptureOnCommitCallbacks,
) -> None:
    """A save is visible on the next read, not after the cache expires."""
    with django_capture_on_commit_callbacks(execute=True):
        row = save("REGISTRATION_MODE", "open")
    assert runtime_settings.get_str("REGISTRATION_MODE") == "open"
    with django_capture_on_commit_callbacks(execute=True):
        row.value = "disabled"
        row.save()
    assert runtime_settings.get_str("REGISTRATION_MODE") == "disabled"


def test_deleting_invalidates_the_cache(
    django_capture_on_commit_callbacks: DjangoCaptureOnCommitCallbacks,
) -> None:
    """Deleting a row returns the setting to its default straight away."""
    with django_capture_on_commit_callbacks(execute=True):
        row = save("REGISTRATION_MODE", "open")
    assert runtime_settings.get_str("REGISTRATION_MODE") == "open"
    with django_capture_on_commit_callbacks(execute=True):
        row.delete()
    assert runtime_settings.get_str("REGISTRATION_MODE") == "invite_only"


def test_cache_outage_falls_back_to_the_database(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """When Redis is down, settings still resolve from the database."""

    def broken(*args: object, **kwargs: object) -> None:
        """Fail like an unreachable Redis."""
        raise RedisError("down")

    save("REGISTRATION_MODE", "open")
    cache = caches["default"]
    monkeypatch.setattr(cache, "get", broken)
    monkeypatch.setattr(cache, "set", broken)
    monkeypatch.setattr(cache, "delete", broken)
    with caplog.at_level("WARNING"):
        assert runtime_settings.get_str("REGISTRATION_MODE") == "open"
        runtime_settings.invalidate_cache()
    assert "runtime settings cache" in caplog.text
