"""The "Simulate as of a past week" form (#521)."""

from django import forms


class SimulationForm(forms.Form):
    """Pick the year and the week the model is frozen at."""

    season = forms.IntegerField(
        label="Year",
        min_value=1869,
        max_value=2200,
        widget=forms.NumberInput(attrs={"inputmode": "numeric"}),
    )
    week = forms.IntegerField(
        label="Frozen at week",
        min_value=2,
        max_value=20,
        help_text="Teams are rated from games before this week, then never refreshed.",
        widget=forms.NumberInput(attrs={"inputmode": "numeric"}),
    )
