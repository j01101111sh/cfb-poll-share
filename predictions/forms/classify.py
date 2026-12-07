"""The "Make predictive" form: a name and the home-field advantage."""

from django import forms

from predictions.models.predictive_model import MAX_HFA, MIN_HFA
from predictions.services.margin import DEFAULT_HFA


class ClassifyForm(forms.Form):
    """Name and home-field advantage for a new predictive model."""

    name = forms.CharField(
        max_length=120,
        help_text="Shown on the model's page. Its link is made from this name.",
    )
    hfa_points = forms.FloatField(
        label="Home-field advantage (points)",
        min_value=MIN_HFA,
        max_value=MAX_HFA,
        initial=DEFAULT_HFA,
        widget=forms.NumberInput(attrs={"step": "0.1", "inputmode": "decimal"}),
        help_text=(
            f"Points added to the home team's margin; zero at neutral sites. "
            f"The default is {DEFAULT_HFA:g}. Allowed: {MIN_HFA:g} to {MAX_HFA:g}. "
            "Fixed once the model makes its first pick."
        ),
    )
