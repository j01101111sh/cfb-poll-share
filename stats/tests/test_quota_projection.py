"""Tests for the quota panel's figures and burn-rate projection."""

from datetime import UTC, datetime, timedelta

import pytest

from core.services.runtime_settings import invalidate_cache
from stats.services.quota_monitor import BudgetLevel
from stats.services.quota_projection import build_quota_panel
from stats.tests.factories import ApiCallLogFactory, QuotaSnapshotFactory

pytestmark = pytest.mark.django_db

# Ten days into a 31-day month.
NOW = datetime(2026, 12, 11, 0, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _fresh_settings_cache() -> None:
    """Drop cached runtime settings, since rows roll back between tests."""
    invalidate_cache()


def _log_calls(count: int) -> None:
    """Log ``count`` requests early in the month."""
    ApiCallLogFactory.create_batch(count, requested_at=NOW - timedelta(days=5))


def test_empty_month_has_no_projection() -> None:
    """With no calls the panel shows zeros and no exhaustion date."""
    panel = build_quota_panel(NOW)
    assert panel.snapshot is None
    assert (panel.used, panel.projected_total, panel.exhausted_on) == (0, 0, None)
    assert panel.level is BudgetLevel.OK
    # No snapshot, so the reset is the start of next month.
    assert panel.resets_at == datetime(2027, 1, 1, tzinfo=UTC)


def test_projects_burn_rate_to_month_end() -> None:
    """100 calls in 10 days is 10 a day, so 310 over a 31-day month."""
    _log_calls(100)
    panel = build_quota_panel(NOW)
    assert panel.calls_per_day == pytest.approx(10.0)
    assert panel.projected_total == 310
    assert not panel.projected_over_limit
    assert panel.exhausted_on is None


def test_projection_over_limit_names_the_exhaustion_date() -> None:
    """A rate that overshoots the limit reports when the budget runs out."""
    _log_calls(500)
    panel = build_quota_panel(NOW)
    assert panel.projected_over_limit
    assert panel.exhausted_on == NOW + timedelta(days=10)


def test_first_hours_of_the_month_use_a_one_day_window() -> None:
    """A few early calls are not extrapolated from a few hours."""
    start = datetime(2026, 12, 1, 2, 0, tzinfo=UTC)
    ApiCallLogFactory.create_batch(4, requested_at=start - timedelta(hours=1))
    panel = build_quota_panel(start)
    assert panel.calls_per_day == pytest.approx(4.0)
    assert panel.projected_total == 124


def test_snapshot_supplies_the_reset_and_reported_use() -> None:
    """A snapshot with a future reset time overrides the assumed one."""
    reset = datetime(2026, 12, 28, 6, 0, tzinfo=UTC)
    snapshot = QuotaSnapshotFactory.create(
        taken_at=NOW - timedelta(hours=2), used=300, remaining=700, resets_at=reset
    )
    panel = build_quota_panel(NOW)
    assert panel.snapshot == snapshot
    assert panel.resets_at == reset
    assert panel.used == 300


def test_past_reset_time_falls_back_to_next_month() -> None:
    """A stale reset time in the past is ignored."""
    QuotaSnapshotFactory.create(
        taken_at=NOW - timedelta(days=1), resets_at=NOW - timedelta(hours=1)
    )
    assert build_quota_panel(NOW).resets_at == datetime(2027, 1, 1, tzinfo=UTC)


def test_pause_level_is_reported() -> None:
    """Usage at the pause threshold shows as paused."""
    _log_calls(960)
    assert build_quota_panel(NOW).level is BudgetLevel.PAUSED


def test_panel_includes_the_schedule_projection() -> None:
    """The panel carries what the active sync schedule costs in a peak month."""
    panel = build_quota_panel(NOW)
    assert panel.schedule.total > 0
    assert panel.schedule.limit == panel.limit
