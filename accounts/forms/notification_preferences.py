"""The notification preferences form."""

from django import forms
from django.http import QueryDict

from accounts.models import User
from accounts.services.notification_preferences import choices_for


class NotificationPreferencesForm(forms.Form):
    """One checkbox per kind of notification the member can receive."""

    kinds = forms.MultipleChoiceField(
        label="Notify me about",
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )

    def __init__(self, user: User, data: QueryDict | None = None) -> None:
        """Build the checkboxes for ``user`` and tick the ones that are on."""
        super().__init__(data)
        options = choices_for(user)
        field = self.fields["kinds"]
        assert isinstance(field, forms.MultipleChoiceField)  # nosec B101  # declared above
        field.choices = [(option.kind, option.label) for option in options]
        self.initial["kinds"] = [option.kind for option in options if option.enabled]
