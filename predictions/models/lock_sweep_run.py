"""A record of one finished lock sweep, read by the operations dashboard."""

from typing import override

from django.db import models


class LockSweepRun(models.Model):
    """What one lock sweep did, kept so staff can see that sweeps are running.

    The sweep writes one row when it finishes and prunes rows older than
    ``RETENTION_DAYS``. Counts are summed over every active model.
    """

    RETENTION_DAYS = 30

    started_at = models.DateTimeField()
    finished_at = models.DateTimeField(db_index=True)
    models_swept = models.PositiveIntegerField()
    picks = models.PositiveIntegerField()
    no_picks = models.PositiveIntegerField()
    missed = models.PositiveIntegerField()
    failed_models = models.PositiveIntegerField()

    class Meta:
        """Newest first."""

        ordering = ("-finished_at", "-id")

    @override
    def __str__(self) -> str:
        """Return the finish time."""
        return f"Sweep finished {self.finished_at.isoformat()}"
