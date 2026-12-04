"""Form for setting or rotating the CFBD API key."""

from django import forms


class CfbdKeyForm(forms.Form):
    """A single write-only field: the key is never sent back to the browser."""

    api_key = forms.CharField(
        label="New CFBD API key",
        max_length=256,
        strip=True,
        widget=forms.PasswordInput(attrs={"autocomplete": "off"}),
    )
