"""The sign-in form, with rate limiting and one message for every failure."""

from typing import Any, override

from django import forms
from django.contrib.auth.forms import AuthenticationForm, UsernameField
from django.core.exceptions import ValidationError

from accounts.services.client_ip import client_ip
from accounts.services.login_throttle import (
    is_login_blocked,
    record_login_failure,
    record_login_success,
)

# The same text for a wrong password, an unknown username, an inactive account
# and (checked first) a lockout, so nothing reveals which usernames exist.
INVALID_LOGIN = "That username and password did not match. Check them and try again."
TOO_MANY_ATTEMPTS = "Too many failed attempts. Wait a few minutes and try again."


class LoginForm(AuthenticationForm):  # ty: ignore[missing-type-argument]  # not subscriptable at runtime
    """Django's sign-in form with throttling and uniform error messages."""

    error_messages = {  # noqa: RUF012  # Django's own pattern: a class-level dict
        "invalid_login": INVALID_LOGIN,
        "inactive": INVALID_LOGIN,
    }

    # Declared again only to add browser hints for password managers.
    username = UsernameField(
        widget=forms.TextInput(
            attrs={
                "autocomplete": "username",
                "autocapitalize": "none",
                "autofocus": True,
            }
        )
    )
    password = forms.CharField(
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )

    @override
    def clean(self) -> dict[str, Any]:
        """Refuse locked-out attempts, then check the password and count misses."""
        username = str(self.data.get(self.username_field.name, ""))
        ip = client_ip(self.request) if self.request else "unknown"
        if is_login_blocked(ip=ip, username=username):
            raise ValidationError(TOO_MANY_ATTEMPTS, code="throttled")
        try:
            cleaned = super().clean()
        except ValidationError:
            record_login_failure(ip=ip, username=username)
            raise
        record_login_success(username=username)
        return cleaned
