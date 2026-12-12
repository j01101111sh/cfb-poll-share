"""The "Run a historical backtest" form (#500)."""

from django import forms


class BacktestForm(forms.Form):
    """Pick the past season to forecast."""

    season = forms.IntegerField(
        label="Season to backtest",
        min_value=1869,
        max_value=2200,
        help_text=(
            "Every finished regular-season game is forecast from the games "
            "before its week. Seasons not in the database cannot be run."
        ),
        widget=forms.NumberInput(attrs={"inputmode": "numeric"}),
    )
