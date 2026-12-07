"""The "Fork as next version" form."""

from django import forms

from predictions.models.predictive_model import MAX_HFA, MIN_HFA


class ForkForm(forms.Form):
    """The one thing a fork can change without a new recipe: home-field advantage."""

    hfa_points = forms.FloatField(
        label="Home-field advantage (points)",
        min_value=MIN_HFA,
        max_value=MAX_HFA,
        widget=forms.NumberInput(attrs={"step": "0.1", "inputmode": "decimal"}),
    )
