"""Pre-computed season totals for one model."""

from typing import override

from django.db import models

from predictions.models.predictive_model import PredictiveModel
from predictions.models.result_counts import ResultCounts
from stats.models import Season


class ModelSeasonSummary(ResultCounts):
    """A model's graded totals for one season, rebuildable from ``GradeResult``."""

    model = models.ForeignKey(
        PredictiveModel, on_delete=models.CASCADE, related_name="season_summaries"
    )
    season = models.ForeignKey(Season, on_delete=models.PROTECT, related_name="+")

    class Meta:
        """One row per model and season."""

        ordering = ("-season_id", "model_id")
        constraints = (
            models.UniqueConstraint(
                fields=("model", "season"), name="model_season_summary_unique"
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the model and season."""
        return f"model {self.model_id} season {self.season_id}"
