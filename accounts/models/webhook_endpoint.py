"""A place staff have told this instance to post to."""

from typing import override

from django.conf import settings
from django.db import models

from accounts.models.webhook_provider import WebhookProvider


class WebhookEndpoint(models.Model):
    """One outgoing webhook, configured by staff for the whole instance.

    The URL and the optional secret are stored as Fernet tokens
    (``core.services.secret_values``); the plain values are never kept, shown
    or logged. An empty ``events`` list subscribes the endpoint to every event.
    ``allow_private`` lets a self-hosted target on a private or loopback address
    (such as a home ntfy server) be used; it never allows link-local addresses.
    """

    name = models.CharField(max_length=80, unique=True)
    provider = models.CharField(max_length=10, choices=list(WebhookProvider.choices))
    url_encrypted = models.TextField()
    secret_encrypted = models.TextField(blank=True)
    events = models.JSONField(default=list, blank=True)
    allow_private = models.BooleanField(default=False)
    enabled = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        """Alphabetical, so the ops page is stable."""

        ordering = ("name",)

    @override
    def __str__(self) -> str:
        """Return the name only, never the URL."""
        return self.name
