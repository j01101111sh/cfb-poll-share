"""Recurring jobs owned by the stats app."""

from datetime import time

from core.services.schedules import Daily, RecurringJob
from stats.tasks.snapshot_quota import snapshot_quota

RECURRING_JOBS: tuple[RecurringJob, ...] = (
    RecurringJob(
        name="stats.snapshot_quota",
        task=snapshot_quota,
        schedule=Daily(time(8, 0), "UTC"),
    ),
)
