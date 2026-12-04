"""Recurring jobs owned by the stats app."""

from datetime import time, timedelta

from core.services.schedules import Daily, Every, RecurringJob
from stats.tasks.first_sync import first_sync
from stats.tasks.snapshot_quota import snapshot_quota

RECURRING_JOBS: tuple[RecurringJob, ...] = (
    RecurringJob(
        name="stats.snapshot_quota",
        task=snapshot_quota,
        schedule=Daily(time(8, 0), "UTC"),
    ),
    RecurringJob(
        name="stats.first_sync",
        task=first_sync,
        # Costs nothing once any sync has run, so it can poll for a new key.
        schedule=Every(timedelta(minutes=5)),
    ),
)
