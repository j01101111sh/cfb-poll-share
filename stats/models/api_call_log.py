"""One row per request the CFBD client sent."""

from typing import override

from django.db import models


class ApiCallLog(models.Model):
    """A single HTTP attempt against the CollegeFootballData API.

    Retries are separate rows, because each attempt counts against the monthly
    quota. The API key is never stored here: it travels in a header, and
    ``params`` holds only the query string.
    """

    class Outcome(models.TextChoices):
        """How an attempt ended."""

        OK = "ok", "OK"
        HTTP_ERROR = "http_error", "HTTP error"
        RATE_LIMITED = "rate_limited", "Rate limited"
        NETWORK_ERROR = "network_error", "Network error"
        INVALID_BODY = "invalid_body", "Invalid body"

    requested_at = models.DateTimeField(db_index=True)
    endpoint = models.CharField(max_length=200)
    params = models.JSONField(default=dict, blank=True)
    # Null when no response arrived (timeout, connection error).
    status_code = models.PositiveSmallIntegerField(null=True, blank=True)
    outcome = models.CharField(max_length=20, choices=Outcome.choices)
    # 1 for the first try of a request, 2 for the first retry, and so on.
    attempt = models.PositiveSmallIntegerField(default=1)
    duration_ms = models.PositiveIntegerField()
    response_bytes = models.PositiveIntegerField(default=0)
    error = models.CharField(max_length=200, blank=True)
    # Kept when the run is pruned: these rows still count against the quota.
    sync_run = models.ForeignKey(
        "stats.SyncRun",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="api_calls",
    )

    class Meta:
        """Model options."""

        ordering = ("-requested_at", "-id")
        indexes = (models.Index(fields=["endpoint", "requested_at"]),)

    @override
    def __str__(self) -> str:
        """Return the endpoint and how the attempt ended."""
        return f"{self.endpoint} ({self.outcome})"
