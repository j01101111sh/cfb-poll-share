"""Tests for the projected monthly calls of the sync schedule."""

from collections.abc import Iterator

import pytest

from core.services import runtime_settings
from stats.services.sync_projection import calls_per_weekly_sync, project_schedule
from stats.services.sync_registry import GAMES, LINES, SyncRegistry, SyncResult

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def clean_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Start without environment overrides and drop cached settings after."""
    for key in (
        "SYNC_STATUS_INTERVAL_MINUTES",
        "QUOTA_SNAPSHOT_MIN_INTERVAL_MINUTES",
        "QUOTA_REFRESH_INTERVAL_DAYS",
    ):
        monkeypatch.delenv(key, raising=False)
    runtime_settings.invalidate_cache()
    yield
    runtime_settings.invalidate_cache()


def test_weekly_calls_sum_the_week_costs_of_registered_resources() -> None:
    """Games and lines appear in the weekly runs: games twice, lines once."""
    custom = SyncRegistry()
    custom.register(GAMES, lambda context: SyncResult())
    custom.register(LINES, lambda context: SyncResult(), week_calls=3)
    # Games run for the finished week and the prior one; lines once.
    assert calls_per_weekly_sync(custom) == 1 + 1 + 3


def test_default_schedule_projects_under_sixty_percent() -> None:
    """The default cadence leaves headroom in the free tier."""
    projection = project_schedule(1000)
    assert projection.total == (
        projection.weekly_calls + projection.status_calls + projection.snapshot_calls
    )
    assert projection.percent < 60


def test_longer_refresh_interval_costs_fewer_snapshots(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A daily refresh costs more snapshot calls than the weekly default."""
    default = project_schedule(1000)
    monkeypatch.setenv("QUOTA_REFRESH_INTERVAL_DAYS", "1")
    runtime_settings.invalidate_cache()
    assert project_schedule(1000).snapshot_calls > default.snapshot_calls


def test_shorter_status_interval_costs_more(monkeypatch: pytest.MonkeyPatch) -> None:
    """Halving the interval doubles the status calls."""
    default = project_schedule(1000)
    monkeypatch.setenv("SYNC_STATUS_INTERVAL_MINUTES", "15")
    shorter = project_schedule(1000)
    assert shorter.status_calls == pytest.approx(2 * default.status_calls, abs=2)
    assert shorter.total > default.total
