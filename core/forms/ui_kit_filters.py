"""Sample filter form rendered by the UI kit page's filter bar."""

from django import forms

CONFERENCE_CHOICES: tuple[tuple[str, str], ...] = (
    ("", "All conferences"),
    ("east", "East"),
    ("west", "West"),
)


class UiKitFilterForm(forms.Form):
    """Search and conference filters for the UI kit's sample table."""

    q = forms.CharField(label="Search teams", required=False, max_length=50)
    conference = forms.ChoiceField(
        label="Conference", choices=CONFERENCE_CHOICES, required=False
    )
