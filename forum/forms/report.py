"""The report-a-post form."""

from django import forms

from forum.models import MAX_DETAILS_LENGTH, ReportReason


class ReportForm(forms.Form):
    """Why a post is being reported, with an optional note for staff."""

    reason = forms.ChoiceField(label="Reason", choices=ReportReason.choices)
    details = forms.CharField(
        label="Details (optional)",
        required=False,
        max_length=MAX_DETAILS_LENGTH,
        strip=True,
        widget=forms.Textarea(attrs={"rows": 3}),
    )
