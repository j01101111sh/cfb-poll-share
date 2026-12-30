"""The options half of the ranking builder (the stat rows are parsed apart)."""

from typing import Any

from django import forms

from rankings.forms.adjustment import ADJUST_FIELDS, AdjustmentFormMixin
from rankings.forms.game_filter import GAME_FILTER_FIELDS, GameFilterFormMixin
from rankings.forms.prior_season import PRIOR_FIELDS, PriorSeasonFormMixin
from rankings.models import RankingConfig
from stats.models import Season


class RankingBuilderForm(
    AdjustmentFormMixin, GameFilterFormMixin, PriorSeasonFormMixin
):
    """Title, season, cohort, scoring options and visibility of one ranking."""

    class Meta:
        """Form options."""

        model = RankingConfig
        fields = (
            "title",
            "season",
            "cohort",
            "conference",
            "normalization",
            "missing_policy",
            *PRIOR_FIELDS,
            *GAME_FILTER_FIELDS,
            *ADJUST_FIELDS,
            "visibility",
        )

    def __init__(self, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401  # forwards Django's own signature
        """Label the blank choices and order seasons newest first."""
        super().__init__(*args, **kwargs)
        season = self.fields["season"]
        if isinstance(season, forms.ModelChoiceField):
            season.queryset = Season.objects.order_by("-year")
            season.empty_label = "Current season"
        conference = self.fields["conference"]
        if (
            isinstance(conference, forms.ModelChoiceField)
            and conference.queryset is not None
        ):
            conference.empty_label = "Not used"
            conference.queryset = conference.queryset.order_by("name")
