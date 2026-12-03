"""Form that asks for the email address to send a reset link to."""

from django import forms


class PasswordResetRequestForm(forms.Form):
    """One email field. It never says whether an account uses the address."""

    email = forms.EmailField(
        max_length=254,
        widget=forms.EmailInput(
            attrs={"autocomplete": "email", "autocapitalize": "none", "autofocus": True}
        ),
    )
