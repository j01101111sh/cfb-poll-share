"""Recurring jobs owned by the predictions app."""

from datetime import time, timedelta

from django.conf import settings

from core.services.schedules import Every, RecurringJob, Weekly
from predictions.tasks.lock_sweep import lock_sweep
from predictions.tasks.webhook_recaps import send_grading_recap, send_lock_recap

RECURRING_JOBS: tuple[RecurringJob, ...] = (
    RecurringJob(
        name="predictions.lock_sweep",
        task=lock_sweep,
        # Reads the database only, so a short interval costs no CFBD calls.
        schedule=Every(timedelta(minutes=settings.LOCK_SWEEP_INTERVAL_MINUTES)),
    ),
    RecurringJob(
        name="predictions.lock_recap",
        task=send_lock_recap,
        # Saturday evening Eastern, after the day's kickoff windows have passed.
        schedule=Weekly(5, time(18, 0), "America/New_York"),
    ),
    RecurringJob(
        name="predictions.grading_recap",
        task=send_grading_recap,
        # Sunday midday Eastern, once Saturday's games are all graded.
        schedule=Weekly(6, time(12, 0), "America/New_York"),
    ),
)
