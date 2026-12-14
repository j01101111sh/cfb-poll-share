"""Form for the backfill wizard: which seasons and which resources."""

from typing import Any, override

from django import forms

from stats.services import backfill
from stats.services.sync_registry import registry


class BackfillSyncForm(forms.Form):
    """Pick seasons (``2022-2025``) and resources; ``confirm`` marks step two."""

    seasons = forms.CharField(
        label="Seasons",
        max_length=100,
        help_text="For example 2022-2025 or 2021,2023-2024.",
    )
    resources = forms.MultipleChoiceField(
        label="Resources",
        widget=forms.CheckboxSelectMultiple,
        help_text="Tick every resource to load whole seasons; a partial pick runs as an incremental sync.",
    )
    confirm = forms.BooleanField(required=False, widget=forms.HiddenInput)

    @override
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Offer every registered resource, none ticked until the staff member picks."""
        super().__init__(*args, **kwargs)
        names = registry.names()
        field = self.fields["resources"]
        if not isinstance(field, forms.MultipleChoiceField):  # narrows for ty
            raise TypeError("resources must be a MultipleChoiceField")
        field.choices = [(name, name) for name in names]
        field.initial = []

    def clean_seasons(self) -> str:
        """Check the season spec parses and is in range."""
        spec = str(self.cleaned_data["seasons"])
        try:
            backfill.parse_seasons(spec)
        except backfill.SeasonSpecError as error:
            raise forms.ValidationError(str(error)) from error
        return spec
