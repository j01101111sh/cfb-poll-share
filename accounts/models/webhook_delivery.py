"""One message to one webhook endpoint, and what happened to it."""

from typing import override

from django.db import models

from accounts.models.webhook_endpoint import WebhookEndpoint
from accounts.models.webhook_event import WebhookEvent


class DeliveryStatus(models.TextChoices):
    """Where a delivery stands."""

    PENDING = "pending", "Waiting"
    RETRYING = "retrying", "Failed, will retry"
    SENT = "sent", "Sent"
    FAILED = "failed", "Gave up"


class WebhookDelivery(models.Model):
    """The message and the outcome of sending it.

    The message is stored so a retry sends exactly the same thing. ``link`` is a
    path on this site. ``last_error`` holds an exception class name or an HTTP
    status, never a URL or a response body, so it is safe to show staff.
    """

    endpoint = models.ForeignKey(
        WebhookEndpoint, on_delete=models.CASCADE, related_name="deliveries"
    )
    event = models.CharField(max_length=32, choices=list(WebhookEvent.choices))
    title = models.CharField(max_length=200)
    body = models.TextField(blank=True)
    link = models.CharField(max_length=200, blank=True)
    dedupe_key = models.CharField(max_length=100, blank=True)
    status = models.CharField(
        max_length=10,
        choices=list(DeliveryStatus.choices),
        default=DeliveryStatus.PENDING,
    )
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    response_status = models.PositiveSmallIntegerField(null=True, blank=True)
    last_error = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    delivered_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        """Newest first; an endpoint is told about the same thing once."""

        ordering = ("-created_at", "-pk")
        indexes = [  # noqa: RUF012  # Django's own Meta pattern
            models.Index(
                fields=["status", "next_attempt_at"], name="webhook_delivery_due_idx"
            ),
        ]
        constraints = [  # noqa: RUF012  # Django's own Meta pattern
            models.UniqueConstraint(
                fields=["endpoint", "dedupe_key"],
                condition=~models.Q(dedupe_key=""),
                name="webhook_delivery_unique_dedupe_key",
            ),
        ]

    @override
    def __str__(self) -> str:
        """Describe the delivery by ids, event and status."""
        return f"{self.event} to endpoint {self.endpoint_id}: {self.status}"
