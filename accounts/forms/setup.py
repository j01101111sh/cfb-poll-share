"""The first-admin setup form."""

from typing import Any, override

from django import forms
from django.contrib.auth.password_validation import password_validators_help_text_html
from django.core.exceptions import ValidationError

from accounts.models import User


class SetupForm(forms.Form):
    """Ask for the setup token and the first admin's username and password."""

    token = forms.CharField(
        label="Setup token",
        strip=True,
        widget=forms.TextInput(
            attrs={
                "autocomplete": "off",
                "autocapitalize": "none",
                "spellcheck": "false",
                "autofocus": True,
            }
        ),
        help_text="Printed in the web server's log output when it starts: <code>docker compose logs web</code> under Docker, or the terminal running the web server in a dev container or Codespace.",
    )
    username = forms.CharField(
        label="Admin username",
        max_length=User._meta.get_field("username").max_length,
        widget=forms.TextInput(
            attrs={"autocomplete": "username", "autocapitalize": "none"}
        ),
    )
    password = forms.CharField(
        label="Password",
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        help_text=password_validators_help_text_html(),
    )
    password_confirm = forms.CharField(
        label="Password again",
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    def clean_username(self) -> str:
        """Reject a username that is already taken."""
        username = str(self.cleaned_data["username"])
        User._meta.get_field("username").run_validators(username)
        if User.objects.filter(username=username).exists():
            raise ValidationError("That username is taken.", code="taken")
        return username

    @override
    def clean(self) -> dict[str, Any]:
        """Check that the two passwords match."""
        cleaned = super().clean() or {}
        first = cleaned.get("password")
        second = cleaned.get("password_confirm")
        if first is not None and second is not None and first != second:
            self.add_error("password_confirm", "The two passwords did not match.")
        return cleaned
