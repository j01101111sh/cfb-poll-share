"""The options half of the game-points builder (the rules are parsed apart)."""

from typing import Any

from django import forms

from rankings.models import RankingConfig
from stats.models import Season


class PointsRankingForm(forms.ModelForm[RankingConfig]):
    """Title, season, cohort, sum-or-average and visibility of a game-points ranking.

    The mode is not a field: it is set when the ranking is created and never
    changes.
    """

    class Meta:
        """Form options."""

        model = RankingConfig
        fields = (
            "title",
            "season",
            "cohort",
            "conference",
            "aggregation",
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
