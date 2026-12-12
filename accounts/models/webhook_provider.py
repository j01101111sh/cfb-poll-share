"""The services a webhook endpoint can post to."""

from django.db import models


class WebhookProvider(models.TextChoices):
    """Each provider has its own payload format (see ``webhook_payloads``)."""

    DISCORD = "discord", "Discord"
    SLACK = "slack", "Slack"
    NTFY = "ntfy", "ntfy"
    GENERIC = "generic", "Generic JSON"
