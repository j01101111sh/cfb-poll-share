"""Form for an incremental sync or a one-week re-sync started by staff."""

from typing import Any, override

from django import forms

from stats.services.backfill import MIN_SEASON
from stats.services.season import current_season

MAX_WEEK = 20


class ManualSyncForm(forms.Form):
    """Pick a season and optionally one week; ``confirm`` is set on the second step."""

    season = forms.IntegerField(label="Season", min_value=MIN_SEASON)
    week = forms.IntegerField(
        label="Week (leave empty for the whole season)",
        required=False,
        min_value=1,
        max_value=MAX_WEEK,
    )
    confirm = forms.BooleanField(required=False, widget=forms.HiddenInput)

    @override
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Default the season to the one in progress."""
        super().__init__(*args, **kwargs)
        self.fields["season"].initial = current_season()

    def clean_season(self) -> int:
        """Refuse a season later than the one in progress."""
        season = int(self.cleaned_data["season"])
        if season > current_season():
            raise forms.ValidationError("That season has not started.")
        return season
