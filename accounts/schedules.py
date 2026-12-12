"""Recurring jobs owned by the accounts app."""

from datetime import time

from accounts.tasks.prune_notifications import prune_notifications
from core.services.schedules import Daily, RecurringJob

RECURRING_JOBS: tuple[RecurringJob, ...] = (
    RecurringJob(
        name="accounts.prune_notifications",
        task=prune_notifications,
        # A quiet hour for US college football, outside any sync window.
        schedule=Daily(time(9, 30), "UTC"),
    ),
)
