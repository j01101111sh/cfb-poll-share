"""One row per attempt to sync CFBD data into the warehouse."""

from typing import override

from django.db import models


class SyncRun(models.Model):
    """The ledger entry for one orchestrator run.

    A run covers one season, optionally narrowed to one week. Resources run in
    dependency order and each finished one is appended to
    ``completed_resources``, so a failed run can be resumed by a new run that
    skips them (``resumed_from`` points back at the failed one).
    """

    class Kind(models.TextChoices):
        """Why the run was started."""

        FULL = "full", "Full season"
        INCREMENTAL = "incremental", "Incremental"
        BACKFILL = "backfill", "Backfill"
        STATUS = "status", "Game status"
        REDERIVE = "rederive", "Re-derive from the archive"

    class Status(models.TextChoices):
        """Where the run is."""

        RUNNING = "running", "Running"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"

    kind = models.CharField(max_length=20, choices=Kind.choices)
    season = models.PositiveSmallIntegerField()
    # Null means the whole season.
    week = models.PositiveSmallIntegerField(null=True, blank=True)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.RUNNING, db_index=True
    )
    started_at = models.DateTimeField(db_index=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    # CFBD requests made by this run, retries included.
    calls_used = models.PositiveIntegerField(default=0)
    rows_upserted = models.PositiveIntegerField(default=0)
    error = models.TextField(blank=True)
    # Resource names, in the order they finished.
    completed_resources = models.JSONField(default=list, blank=True)
    # The resource that raised, when ``status`` is failed.
    failed_resource = models.CharField(max_length=50, blank=True)
    # Weeks whose data this run changed; sent with ``sync_completed``.
    weeks_touched = models.JSONField(default=list, blank=True)
    # Set by staff from the ops page; the orchestrator stops before its next resource.
    cancel_requested = models.BooleanField(default=False)
    # Units (a week, a game) each resource finished, by resource name. A resumed
    # run starts with the units of the run it resumes, so it skips them.
    completed_units = models.JSONField(default=dict, blank=True)
    # Units that errored in this run: resource name -> {unit: error text}.
    failed_units = models.JSONField(default=dict, blank=True)
    # The resources this run was asked to sync; null means every registered one.
    requested_resources = models.JSONField(null=True, blank=True)
    # When the post-sync data quality checks last ran for this run (E5-17), and
    # how many findings each check made, capped rows or not.
    quality_checked_at = models.DateTimeField(null=True, blank=True)
    quality_summary = models.JSONField(default=dict, blank=True)
    resumed_from = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="resumptions",
    )

    class Meta:
        """Model options."""

        ordering = ("-started_at", "-id")
        indexes = (models.Index(fields=["kind", "season", "week", "-started_at"]),)

    @override
    def __str__(self) -> str:
        """Return the kind, scope and status."""
        scope = f"{self.season}" + (
            f" week {self.week}" if self.week is not None else ""
        )
        return f"{self.kind} sync {scope} ({self.status})"
