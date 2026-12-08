"""The season selector on the predictive leaderboard."""

from collections.abc import Mapping

from django import forms


class LeaderboardFilterForm(forms.Form):
    """Pick one season or all of them; a stale value falls back to the default."""

    season = forms.ChoiceField(required=False, label="Season", choices=())

    def __init__(
        self,
        data: Mapping[str, str] | None = None,
        *,
        season_choices: list[tuple[str, str]],
    ) -> None:
        """Set the choices from the seasons that have results."""
        super().__init__(data)
        self.fields["season"].choices = season_choices
