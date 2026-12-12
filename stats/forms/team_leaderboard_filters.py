"""The filter bar of the team leaderboard page."""

from django import forms

ALL = "all"


class TeamLeaderboardFilterForm(forms.Form):
    """Season, conference, division and sort stat, plus the tab they apply to.

    Choices are filled in by the page service, because they depend on the data.
    The tab is a hidden field so applying filters stays on the same tab.
    """

    category = forms.CharField(widget=forms.HiddenInput, required=False)
    cols = forms.CharField(widget=forms.HiddenInput, required=False)
    season = forms.ChoiceField(label="Season", required=False)
    # Changing either re-applies the bar, so the other's options follow (#569).
    conference = forms.ChoiceField(
        label="Conference",
        required=False,
        widget=forms.Select(attrs={"data-resubmit": ""}),
    )
    division = forms.ChoiceField(
        label="Division",
        required=False,
        widget=forms.Select(attrs={"data-resubmit": ""}),
    )
    stat = forms.ChoiceField(label="Rank by", required=False)
    minimum = forms.IntegerField(
        label="Minimum sample", required=False, min_value=0, max_value=100_000
    )
    show_all = forms.BooleanField(label="Show teams below the minimum", required=False)
