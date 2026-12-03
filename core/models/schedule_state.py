"""Stored progress of each recurring job the scheduler runs."""

from typing import override

from django.db import models


class ScheduleState(models.Model):
    """When a code-defined recurring job is next due, and when it last fired.

    Jobs themselves are declared in code (each app's ``schedules`` module). This
    row only holds what must survive restarts, and it is the row the scheduler
    locks so that two scheduler processes never enqueue the same run.
    """

    name = models.CharField(max_length=100, unique=True)
    # The schedule's description when ``next_run_at`` was planned. When the
    # code's schedule changes, the next run is planned again from scratch.
    spec = models.CharField(max_length=200)
    next_run_at = models.DateTimeField()
    last_enqueued_at = models.DateTimeField(null=True, blank=True)
    last_task_id = models.CharField(max_length=64, blank=True)

    class Meta:
        """Model options."""

        ordering = ("name",)

    @override
    def __str__(self) -> str:
        """Return the job name."""
        return self.name
