"""The options half of the consensus ranking page (the sources are parsed apart)."""

from typing import Any, cast

from django import forms

from rankings.models import RankingConfig
from stats.models import Season


class ConsensusRankingForm(forms.ModelForm[RankingConfig]):
    """Title, season, week, combine method, unranked rule and visibility.

    Which stats or teams are involved is decided by the sources, so there is no
    cohort field.
    """

    class Meta:
        """Form options."""

        model = RankingConfig
        fields = (
            "title",
            "season",
            "week_season_type",
            "week",
            "combine_method",
            "unranked_rule",
            "visibility",
        )
        labels = {  # noqa: RUF012  # Django Meta convention
            "week_season_type": "Part of the season",
            "week": "Week",
            "combine_method": "How to combine",
            "unranked_rule": "A team a source does not list",
        }

    def __init__(self, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401  # forwards Django's own signature
        """Order seasons newest first and require the week and the method."""
        super().__init__(*args, **kwargs)
        season = self.fields["season"]
        if isinstance(season, forms.ModelChoiceField):
            season.queryset = Season.objects.order_by("-year")
            season.empty_label = "Current season"
        method = self.fields["combine_method"]
        if isinstance(method, forms.ChoiceField):
            method.choices = [
                c for c in cast(list[tuple[str, str]], method.choices) if c[0]
            ]
        for name in ("week", "week_season_type", "combine_method"):
            self.fields[name].required = True
