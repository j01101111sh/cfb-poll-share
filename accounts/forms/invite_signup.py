"""The signup form shown on an invite link."""

from typing import Any, override

from django import forms
from django.contrib.auth.password_validation import password_validators_help_text_html
from django.core.exceptions import ValidationError

from accounts.models import User


class InviteSignupForm(forms.Form):
    """Collect the details for a new account made from an invite.

    This form only checks that the two passwords match. Whether the username,
    email and password are acceptable is decided by ``redeem_invite``, inside
    the transaction that spends the invite, so a rejection costs no use.
    """

    username = forms.CharField(
        label="Username",
        max_length=User._meta.get_field("username").max_length,
        widget=forms.TextInput(
            attrs={
                "autocomplete": "username",
                "autocapitalize": "none",
                "autofocus": True,
            }
        ),
    )
    display_name = forms.CharField(
        label="Display name",
        required=False,
        max_length=User._meta.get_field("display_name").max_length,
        widget=forms.TextInput(attrs={"autocomplete": "nickname"}),
        help_text="Shown to other members. Leave blank to use your username.",
    )
    email = forms.EmailField(
        label="Email (optional)",
        required=False,
        widget=forms.EmailInput(attrs={"autocomplete": "email"}),
    )
    password1 = forms.CharField(
        label="Password",
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        help_text=password_validators_help_text_html(),
    )
    password2 = forms.CharField(
        label="Password again",
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    @override
    def clean(self) -> dict[str, Any]:
        """Check that the two passwords match."""
        cleaned = super().clean() or {}
        first = cleaned.get("password1")
        second = cleaned.get("password2")
        if first and second and first != second:
            self.add_error("password2", "The two passwords do not match.")
        return cleaned

    def add_redemption_errors(self, error: ValidationError) -> None:
        """Show a ``ValidationError`` from ``redeem_invite`` next to its field.

        Password problems come back as a plain list, so they go to the
        password field. Model errors for fields the form lacks become general
        errors.
        """
        if (error_dict := getattr(error, "error_dict", None)) is not None:
            for name, errors in error_dict.items():
                for item in errors:
                    self.add_error(name if name in self.fields else None, item)
        else:
            self.add_error("password1", error)
