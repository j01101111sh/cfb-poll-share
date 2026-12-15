"""Form to add or change a webhook endpoint."""

from typing import Any, override

from django import forms

from accounts.models import WebhookEndpoint, WebhookEvent, WebhookProvider

URL_HELP = (
    "Stored encrypted and never shown again. For Discord and Slack this is the "
    "webhook URL; for ntfy it is the topic URL, such as https://ntfy.sh/your-topic."
)


class WebhookEndpointForm(forms.Form):
    """Fields for one endpoint; a blank URL or secret keeps the saved one."""

    name = forms.CharField(label="Name", max_length=80)
    provider = forms.ChoiceField(label="Service", choices=WebhookProvider.choices)
    url = forms.CharField(label="URL", required=False, help_text=URL_HELP)
    secret = forms.CharField(
        label="Secret (optional)",
        required=False,
        help_text="Signs generic JSON messages (X-Signature-256) or is the ntfy "
        "access token. Stored encrypted.",
    )
    clear_secret = forms.BooleanField(label="Remove the saved secret", required=False)
    events = forms.MultipleChoiceField(
        label="Send these events",
        choices=WebhookEvent.choices,
        required=False,
        widget=forms.CheckboxSelectMultiple,
        help_text="Tick none to send every event.",
    )
    allow_private = forms.BooleanField(
        label="Allow a private or loopback address (a self-hosted service)",
        required=False,
    )
    enabled = forms.BooleanField(label="Enabled", required=False, initial=True)

    @override
    def __init__(
        self, *args: Any, endpoint: WebhookEndpoint | None = None, **kwargs: Any
    ) -> None:
        """Start from ``endpoint`` when editing; the URL and secret stay hidden."""
        self.endpoint = endpoint
        if endpoint is not None:
            # FormView always passes an ``initial`` dict, so merge rather than skip.
            kwargs["initial"] = {
                "name": endpoint.name,
                "provider": endpoint.provider,
                "events": endpoint.events,
                "allow_private": endpoint.allow_private,
                "enabled": endpoint.enabled,
                **(kwargs.get("initial") or {}),
            }
        super().__init__(*args, **kwargs)

    @override
    def clean(self) -> dict[str, Any]:
        """Require a URL when adding, and a unique name."""
        cleaned = super().clean()
        if self.endpoint is None and not cleaned.get("url", "").strip():
            self.add_error("url", "Enter the URL.")
        name = cleaned.get("name", "")
        clash = WebhookEndpoint.objects.filter(name__iexact=name)
        if self.endpoint is not None:
            clash = clash.exclude(pk=self.endpoint.pk)
        if name and clash.exists():
            self.add_error("name", "An endpoint with this name already exists.")
        return cleaned
