"""The season selector, search and filters on the predictive leaderboard."""

from collections.abc import Mapping
from typing import cast

from django import forms

from predictions.services.leaderboard import (
    SORT_CHOICES,
    SORT_SU,
    STATUS_CHOICES,
    BoardFilters,
)
from rankings.services.gallery_filter import KIND_CHOICES, parse_kind


class LeaderboardFilterForm(forms.Form):
    """Pick one season or all of them; a stale value falls back to the default."""

    season = forms.ChoiceField(required=False, label="Season", choices=())
    q = forms.CharField(required=False, label="Search", max_length=100)
    kind = forms.ChoiceField(
        required=False,
        label="Made from",
        choices=[("", "Any kind of ranking"), *KIND_CHOICES],
    )
    status = forms.ChoiceField(
        required=False, label="Status", choices=[("", "Any status"), *STATUS_CHOICES]
    )
    sort = forms.ChoiceField(
        required=False, label="Order by", choices=SORT_CHOICES, initial=SORT_SU
    )

    def __init__(
        self,
        data: Mapping[str, str] | None = None,
        *,
        season_choices: list[tuple[str, str]],
    ) -> None:
        """Set the choices from the seasons that have results."""
        super().__init__(data)
        cast(forms.ChoiceField, self.fields["season"]).choices = season_choices

    def board_filters(self) -> BoardFilters:
        """Return the search and filters to apply; an invalid form applies none."""
        if not self.is_valid():
            return BoardFilters()
        return BoardFilters(
            query=self.cleaned_data["q"].strip(),
            kind=parse_kind(self.cleaned_data["kind"]),
            status=self.cleaned_data["status"],
        )
