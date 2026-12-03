"""The last time each task worker proved it was alive."""

from typing import override

from django.db import models


class WorkerHeartbeat(models.Model):
    """One row per worker, updated each time it runs the heartbeat task."""

    worker_id = models.CharField(max_length=64, unique=True)
    last_run_at = models.DateTimeField()

    class Meta:
        """Model options."""

        ordering = ("-last_run_at",)

    @override
    def __str__(self) -> str:
        """Return the worker id."""
        return self.worker_id
