"""Recurring jobs owned by the predictions app."""

from datetime import timedelta

from django.conf import settings

from core.services.schedules import Every, RecurringJob
from predictions.tasks.lock_sweep import lock_sweep

RECURRING_JOBS: tuple[RecurringJob, ...] = (
    RecurringJob(
        name="predictions.lock_sweep",
        task=lock_sweep,
        # Reads the database only, so a short interval costs no CFBD calls.
        schedule=Every(timedelta(minutes=settings.LOCK_SWEEP_INTERVAL_MINUTES)),
    ),
)
