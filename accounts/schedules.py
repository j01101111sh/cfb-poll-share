"""Recurring jobs owned by the accounts app."""

from datetime import time, timedelta

from accounts.tasks.prune_notifications import prune_notifications
from accounts.tasks.retry_webhooks import retry_webhooks
from core.services.schedules import Daily, Every, RecurringJob

RECURRING_JOBS: tuple[RecurringJob, ...] = (
    RecurringJob(
        name="accounts.prune_notifications",
        task=prune_notifications,
        # A quiet hour for US college football, outside any sync window.
        schedule=Daily(time(9, 30), "UTC"),
    ),
    RecurringJob(
        name="accounts.retry_webhooks",
        task=retry_webhooks,
        # Reads the database and the endpoints only, so no CFBD calls.
        schedule=Every(timedelta(minutes=5)),
    ),
)
