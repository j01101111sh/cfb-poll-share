"""Filters for the staff list of logged CFBD API calls."""

from django import forms

from stats.models import ApiCallLog

# "failed" is every outcome except OK; the rest match one outcome each.
FAILED = "failed"
OUTCOME_CHOICES: tuple[tuple[str, str], ...] = (
    ("", "Any outcome"),
    (FAILED, "Any failure"),
    *((value, str(label)) for value, label in ApiCallLog.Outcome.choices),
)


class ApiCallFilterForm(forms.Form):
    """Narrow the API call list by endpoint, outcome, season, run and date."""

    endpoint = forms.CharField(label="Endpoint contains", required=False, max_length=80)
    outcome = forms.ChoiceField(
        label="Outcome", choices=OUTCOME_CHOICES, required=False
    )
    season = forms.IntegerField(
        label="Season (year param)", required=False, min_value=1869, max_value=2200
    )
    sync_run = forms.IntegerField(label="Sync run id", required=False, min_value=1)
    date_from = forms.DateField(
        label="From (UTC)",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    date_to = forms.DateField(
        label="To (UTC)",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
