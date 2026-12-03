"""The form that creates an invite."""

from django import forms

from accounts.services.invite_management import (
    EXPIRY_LABELS,
    MAX_USES_LIMIT,
    ExpiryPreset,
)


class InviteForm(forms.Form):
    """Pick how long the link works, how many people can use it, and a note."""

    expiry = forms.TypedChoiceField(
        label="Expires after",
        choices=[(preset.value, label) for preset, label in EXPIRY_LABELS.items()],
        coerce=ExpiryPreset,
        initial=ExpiryPreset.SEVEN_DAYS.value,
    )
    max_uses = forms.IntegerField(
        label="Number of uses",
        min_value=1,
        max_value=MAX_USES_LIMIT,
        initial=1,
        help_text="1 makes a single-use link. A higher number lets that many people join.",
    )
    note = forms.CharField(
        label="Note",
        max_length=200,
        required=False,
        help_text="Who it is for. Only people who manage invites see this.",
    )
