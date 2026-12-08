"""An audit record written when grading changes an earlier result."""

from typing import override

from django.db import models

from stats.models import Game


class GradeAuditEvent(models.Model):
    """A game's final score changed after it was graded, so its picks were re-graded.

    Rows are only added. They keep the old and new score so a change in a
    model's record can be traced to the correction that caused it.
    """

    game = models.ForeignKey(Game, on_delete=models.PROTECT, related_name="+")
    previous_score_hash = models.CharField(max_length=64)
    new_score_hash = models.CharField(max_length=64)
    previous_home_points = models.PositiveSmallIntegerField(null=True, blank=True)
    previous_away_points = models.PositiveSmallIntegerField(null=True, blank=True)
    new_home_points = models.PositiveSmallIntegerField()
    new_away_points = models.PositiveSmallIntegerField()
    results_regraded = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        """Newest first."""

        ordering = ("-created_at", "-id")

    @override
    def __str__(self) -> str:
        """Return the game and the hash change."""
        return (
            f"game {self.game_id} re-graded "
            f"{self.previous_score_hash[:8]} to {self.new_score_hash[:8]}"
        )
