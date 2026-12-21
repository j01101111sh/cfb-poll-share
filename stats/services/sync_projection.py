"""Project the CFBD calls a month of the active sync schedule makes.

The projection is for a peak in-season month, with the settings as they are now,
so an admin can see what a change of cadence costs before making it. It reads the
registry's per-resource call counts and never calls CFBD. Out of season the
schedule makes no calls (the daily quota snapshot aside).
"""

from dataclasses import dataclass
from math import ceil

from core.services import runtime_settings
from stats.services.sync_registry import SyncRegistry, registry
from stats.services.sync_schedule import (
    FINISHED_WEEK_RESOURCES,
    PRIOR_WEEK_RESOURCES,
    UPCOMING_WEEK_RESOURCES,
)

WEEKS_PER_MONTH = 4.35
DAYS_PER_MONTH = 30.4
# Hours a week with games is being played, from an hour before kickoff to the
# last final whistle: about 12 on Saturday plus a few on Thursday, Friday and Monday.
GAME_HOURS_PER_WEEK = 14
# Days a week that a sync runs, and so can trigger a post-sync quota snapshot:
# the weekly day and the usual game days.
ACTIVE_DAYS_PER_WEEK = 4
MINUTES_PER_DAY = 24 * 60


@dataclass(frozen=True, slots=True, kw_only=True)
class ScheduleProjection:
    """Projected CFBD calls in a peak in-season month."""

    weekly_calls: int
    status_calls: int
    snapshot_calls: int
    limit: int

    @property
    def total(self) -> int:
        """Return all projected calls in the month."""
        return self.weekly_calls + self.status_calls + self.snapshot_calls

    @property
    def percent(self) -> float:
        """Return the total as a percent of the monthly limit."""
        return 100 * self.total / self.limit


def calls_per_weekly_sync(sync_registry: SyncRegistry = registry) -> int:
    """Return the CFBD calls one weekly sync makes, for the registered resources."""
    total = 0
    for names in (
        FINISHED_WEEK_RESOURCES,
        PRIOR_WEEK_RESOURCES,
        UPCOMING_WEEK_RESOURCES,
    ):
        total += sum(
            sync_registry.get(name).effective_week_calls()
            for name in names
            if sync_registry.has(name)
        )
    return total


def project_schedule(
    limit: int, sync_registry: SyncRegistry = registry
) -> ScheduleProjection:
    """Project a peak in-season month against a monthly ``limit``.

    Counts the weekly syncs, the game-day status syncs (one call each) and the
    quota snapshots: one per ``QUOTA_REFRESH_INTERVAL_DAYS`` from the scheduled
    task, plus the post-sync ones, at most one per snapshot interval on each
    active day.
    """
    interval = runtime_settings.get_int("SYNC_STATUS_INTERVAL_MINUTES")
    snapshot_interval = runtime_settings.get_int("QUOTA_SNAPSHOT_MIN_INTERVAL_MINUTES")
    refresh_days = runtime_settings.get_int("QUOTA_REFRESH_INTERVAL_DAYS")
    weekly = calls_per_weekly_sync(sync_registry) * WEEKS_PER_MONTH
    status_runs_per_week = ceil(GAME_HOURS_PER_WEEK * 60 / interval)
    status = status_runs_per_week * WEEKS_PER_MONTH
    post_sync = (
        ACTIVE_DAYS_PER_WEEK
        * WEEKS_PER_MONTH
        * ceil(MINUTES_PER_DAY / snapshot_interval)
    )
    return ScheduleProjection(
        weekly_calls=round(weekly),
        status_calls=round(status),
        snapshot_calls=round(DAYS_PER_MONTH / refresh_days + post_sync),
        limit=limit,
    )
