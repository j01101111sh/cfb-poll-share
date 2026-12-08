"""Which final score of a game was last graded."""

from typing import override

from django.db import models

from stats.models import Game


class GradedScore(models.Model):
    """The ledger of grading runs: one row per game, holding the score hash.

    Grading compares a game's current score hash with this row to decide whether
    the game became final or its score was corrected since it was last graded.
    """

    game = models.OneToOneField(
        Game, on_delete=models.PROTECT, related_name="graded_score"
    )
    score_hash = models.CharField(max_length=64)
    graded_at = models.DateTimeField()

    @override
    def __str__(self) -> str:
        """Return the game and the short hash."""
        return f"game {self.game_id} graded at {self.score_hash[:8]}"
