"""A cached rest-of-season simulation for one model (ADR 0012)."""

from typing import override

from django.db import models

from predictions.models.predictive_model import PredictiveModel
from stats.models import Season


class SeasonProjection(models.Model):
    """The latest simulation of one model's season.

    A projection is provisional: it is not a pick, is never graded and never
    reaches the leaderboard. It is replaced in place each time it is
    recomputed. ``result`` holds per-team odds and per-conference race odds as
    plain JSON; ``seed`` and ``runs`` make it reproducible.
    """

    model = models.ForeignKey(
        PredictiveModel, on_delete=models.CASCADE, related_name="season_projections"
    )
    season = models.ForeignKey(Season, on_delete=models.PROTECT, related_name="+")
    as_of = models.DateTimeField(
        help_text="Ratings use only games that kicked off before this moment."
    )
    runs = models.PositiveIntegerField()
    seed = models.BigIntegerField()
    games_simulated = models.PositiveIntegerField()
    games_unmodeled = models.PositiveIntegerField()
    result = models.JSONField(default=dict, blank=True)
    computed_at = models.DateTimeField(auto_now=True)

    class Meta:
        """One projection per model and season."""

        ordering = ("-season_id", "model_id")
        constraints = (
            models.UniqueConstraint(
                fields=("model", "season"), name="season_projection_unique"
            ),
            models.CheckConstraint(
                condition=models.Q(runs__gte=1), name="season_projection_runs_positive"
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the model and season."""
        return f"projection of model {self.model_id} for season {self.season_id}"
