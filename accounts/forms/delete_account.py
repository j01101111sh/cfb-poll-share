"""Confirm account deletion with the current password."""

from typing import override

from django import forms

from accounts.models import User


class DeleteAccountForm(forms.Form):
    """Ask for the current password before an account is deleted."""

    password = forms.CharField(
        label="Current password",
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )

    def __init__(self, user: User, *args: object, **kwargs: object) -> None:
        """Remember whose password to check."""
        super().__init__(*args, **kwargs)  # ty: ignore[invalid-argument-type]  # django-types forwards loosely
        self.user = user

    def clean_password(self) -> str:
        """Reject a password that does not match the signed-in account."""
        password = str(self.cleaned_data["password"])
        if not self.user.check_password(password):
            raise forms.ValidationError("That password is not correct.")
        return password

    @override
    def __str__(self) -> str:  # ty: ignore[incompatible-method-override]  # stubs make RenderableMixin.__str__ return SafeString
        """Return a short label for logs and debugging."""
        return f"DeleteAccountForm(user_id={self.user.pk})"
