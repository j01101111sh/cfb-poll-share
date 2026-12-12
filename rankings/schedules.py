"""Recurring jobs owned by the rankings app."""

from datetime import timedelta

from core.services.schedules import Every, RecurringJob
from rankings.tasks.publish_group_poll import publish_group_poll

RECURRING_JOBS: tuple[RecurringJob, ...] = (
    RecurringJob(
        name="rankings.publish_group_poll",
        task=publish_group_poll,
        # Reads the database only, so a short interval costs no CFBD calls; a new
        # poll week is picked up within the hour.
        schedule=Every(timedelta(hours=1)),
    ),
)
