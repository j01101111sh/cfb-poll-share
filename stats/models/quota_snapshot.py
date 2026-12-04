"""A reading of the CFBD quota, taken from ``/info``."""

from typing import override

from django.db import models


class QuotaSnapshot(models.Model):
    """What CFBD said about the key's monthly quota at one moment.

    The counts can be null: ``/info`` does not always report them. The
    ``local_calls`` column keeps what our own ``ApiCallLog`` counted for the
    month at the same moment, so a gap between the two shows that something
    else is spending the same key.
    """

    class Source(models.TextChoices):
        """Why the snapshot was taken."""

        SYNC = "sync", "After a sync"
        DAILY = "daily", "Daily check"
        MANUAL = "manual", "Manual"

    taken_at = models.DateTimeField(db_index=True)
    source = models.CharField(max_length=10, choices=Source.choices)
    limit = models.PositiveIntegerField(null=True, blank=True)
    used = models.PositiveIntegerField(null=True, blank=True)
    remaining = models.PositiveIntegerField(null=True, blank=True)
    resets_at = models.DateTimeField(null=True, blank=True)
    # Requests our ledger counted for the calendar month, at ``taken_at``.
    local_calls = models.PositiveIntegerField(default=0)
    sync_run = models.ForeignKey(
        "stats.SyncRun",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="quota_snapshots",
    )

    class Meta:
        """Model options."""

        ordering = ("-taken_at", "-id")

    @override
    def __str__(self) -> str:
        """Return when the snapshot was taken and the reported usage."""
        return f"Quota {self.used}/{self.limit} at {self.taken_at:%Y-%m-%d %H:%M}"
