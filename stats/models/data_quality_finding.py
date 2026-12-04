"""One problem a post-sync data quality check found."""

from typing import override

from django.db import models


class DataQualityFinding(models.Model):
    """A suspect row that a check flagged after a sync run.

    Findings never block a sync (E5-17). They are stored per run so the ops
    dashboard can show what the latest check found; a clean run stores none, and
    ``SyncRun.quality_summary`` holds the full counts even when the stored
    rows were capped.
    """

    class Check(models.TextChoices):
        """The checks that run after a sync."""

        COMPLETED_WITHOUT_SCORE = "completed_without_score", "Completed without score"
        DUPLICATE_GAME = "duplicate_game", "Duplicate game"
        TEAM_WITHOUT_SEASON = "team_without_season", "Team without a season"
        STAT_OUT_OF_RANGE = "stat_out_of_range", "Stat out of range"

    sync_run = models.ForeignKey(
        "stats.SyncRun", on_delete=models.CASCADE, related_name="quality_findings"
    )
    kind = models.CharField(max_length=40, choices=list(Check.choices))
    # What is wrong, for example "Game 401234567" or "team.off_ppa for 2026 Ohio State".
    subject = models.CharField(max_length=200)
    message = models.CharField(max_length=300)

    class Meta:
        """Model options."""

        ordering = ("kind", "id")
        indexes = (models.Index(fields=["sync_run", "kind"]),)

    @override
    def __str__(self) -> str:
        """Return the check and its subject."""
        return f"{self.get_kind_display()}: {self.subject}"
