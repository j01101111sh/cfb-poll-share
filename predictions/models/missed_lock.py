"""A record that a model's pick for a game was never locked in time."""

from typing import override

from django.db import models

from predictions.models.predictive_model import PredictiveModel
from stats.models import Game


class MissedLock(models.Model):
    """The lock window for a game closed with no pick from the model.

    This happens when the worker or scheduler was down for the whole window, or
    when the model started tracking too late. The game is excluded from the
    model's grading and is never picked afterwards: a pick made after the
    window could have seen information the model should not have had. The
    record is final, even if a sync later moves the kickoff.

    ``deadline`` is the instant the window closed (the kickoff, or for a game
    with no kickoff time the start of its day), kept so the record stays
    explainable after the game moves.
    """

    model = models.ForeignKey(
        PredictiveModel, on_delete=models.PROTECT, related_name="missed_locks"
    )
    game = models.ForeignKey(Game, on_delete=models.PROTECT, related_name="+")
    deadline = models.DateTimeField()
    detected_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        """One record per model and game."""

        ordering = ("deadline", "game_id", "model_id")
        constraints = (
            models.UniqueConstraint(
                fields=("model", "game"), name="missed_lock_unique"
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the model and game."""
        return f"{self.model_id} missed game {self.game_id}"
