"""The filters on the weekly slate: season, part of the season, and which games."""

from collections.abc import Mapping
from typing import cast

from django import forms

from predictions.services.weekly_slate import VIEW_ALL, VIEW_DISAGREEMENTS
from stats.models import SeasonType


class WeeklySlateFilterForm(forms.Form):
    """Choose a season, regular or postseason, and all games or disagreements."""

    season = forms.ChoiceField(required=False, label="Season", choices=())
    part = forms.ChoiceField(
        required=False,
        label="Part of the season",
        choices=list(SeasonType.choices),
        initial=SeasonType.REGULAR.value,
    )
    view = forms.ChoiceField(
        required=False,
        label="Show",
        choices=[
            (VIEW_ALL, "All games"),
            (VIEW_DISAGREEMENTS, "Biggest disagreements"),
        ],
        initial=VIEW_ALL,
    )

    def __init__(
        self,
        data: Mapping[str, str] | None = None,
        *,
        season_choices: list[tuple[str, str]],
    ) -> None:
        """Set the season choices from the seasons that have games."""
        super().__init__(data)
        cast(forms.ChoiceField, self.fields["season"]).choices = season_choices
