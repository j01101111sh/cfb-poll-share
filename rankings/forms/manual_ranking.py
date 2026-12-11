"""The options half of the hand-ordered ranking page (the team order is parsed apart)."""

from typing import Any

from django import forms

from rankings.models import RankingConfig
from stats.models import Season


class ManualRankingForm(forms.ModelForm[RankingConfig]):
    """Title, season, cohort, week and visibility of a hand-ordered ranking.

    The cohort decides which teams the picker offers. The mode is not a field:
    it is set when the ranking is created and never changes.
    """

    class Meta:
        """Form options."""

        model = RankingConfig
        fields = (
            "title",
            "season",
            "cohort",
            "conference",
            "week_season_type",
            "week",
            "visibility",
        )
        labels = {"week_season_type": "Part of the season", "week": "Week"}  # noqa: RUF012  # Django Meta convention

    def __init__(self, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401  # forwards Django's own signature
        """Label the blank choices, order seasons newest first and require the week."""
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
        self.fields["week"].required = True
        self.fields["week_season_type"].required = True
