"""Pre-computed weekly totals for one model."""

from typing import override

from django.db import models

from predictions.models.predictive_model import PredictiveModel
from predictions.models.result_counts import ResultCounts
from stats.models import Season
from stats.models.game import SeasonType


class ModelWeekSummary(ResultCounts):
    """A model's graded totals for one week of one season.

    Counts are for that week alone; the running total through a week is the sum
    of the weeks up to it (see ``result_summaries.cumulative_through``).
    """

    model = models.ForeignKey(
        PredictiveModel, on_delete=models.CASCADE, related_name="week_summaries"
    )
    season = models.ForeignKey(Season, on_delete=models.PROTECT, related_name="+")
    season_type = models.CharField(max_length=20, choices=list(SeasonType.choices))
    week = models.PositiveSmallIntegerField()

    class Meta:
        """One row per model, season, season type and week."""

        ordering = ("-season_id", "season_type", "week", "model_id")
        constraints = (
            models.UniqueConstraint(
                fields=("model", "season", "season_type", "week"),
                name="model_week_summary_unique",
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the model, season and week."""
        return f"model {self.model_id} {self.season_id} {self.season_type} week {self.week}"
