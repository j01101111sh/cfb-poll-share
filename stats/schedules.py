"""Recurring jobs owned by the stats app."""

from datetime import time, timedelta

from core.services.schedules import Daily, Every, RecurringJob
from stats.tasks.check_quota_on_create import check_quota_on_create
from stats.tasks.first_sync import first_sync
from stats.tasks.prune_raw_archive import prune_raw_archive
from stats.tasks.snapshot_quota import snapshot_quota
from stats.tasks.status_sync import status_sync
from stats.tasks.weekly_sync import weekly_sync

RECURRING_JOBS: tuple[RecurringJob, ...] = (
    RecurringJob(
        name="stats.prune_raw_archive",
        task=prune_raw_archive,
        schedule=Daily(time(9, 30), "UTC"),
    ),
    RecurringJob(
        name="stats.snapshot_quota",
        task=snapshot_quota,
        schedule=Daily(time(8, 0), "UTC"),
    ),
    RecurringJob(
        name="stats.check_quota_on_create",
        task=check_quota_on_create,
        # Costs nothing unless QUOTA_CHECK_ON_CREATE is on and no /info call was
        # ever made, so it can poll for a new key like first_sync.
        schedule=Every(timedelta(minutes=5)),
    ),
    RecurringJob(
        name="stats.first_sync",
        task=first_sync,
        # Costs nothing once any sync has run, so it can poll for a new key.
        schedule=Every(timedelta(minutes=5)),
    ),
    RecurringJob(
        name="stats.weekly_sync",
        task=weekly_sync,
        # Hourly so the weekday and hour are runtime settings; the task makes no
        # call unless the weekly slot has come and the season is under way.
        schedule=Every(timedelta(hours=1)),
    ),
    RecurringJob(
        name="stats.status_sync",
        task=status_sync,
        # Checks the stored games each tick; the interval between syncs is the
        # SYNC_STATUS_INTERVAL_MINUTES setting, rounded up to a multiple of this.
        schedule=Every(timedelta(minutes=5)),
    ),
)
