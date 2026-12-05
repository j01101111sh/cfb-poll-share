"""One row per successful CFBD call, pointing at the archived body."""

from typing import override

from django.db import models


class RawResponse(models.Model):
    """The archive entry for one successful CFBD request (ADR 0005).

    Re-deriving a stat reads the newest entry for an endpoint and params through
    ``stats.services.raw_archive`` and never calls CFBD.
    """

    call = models.OneToOneField(
        "stats.ApiCallLog", on_delete=models.CASCADE, related_name="raw_response"
    )
    endpoint = models.CharField(max_length=200)
    # Hex SHA-256 of the canonical JSON of the query params.
    params_hash = models.CharField(max_length=64)
    # The ``year`` param, when there is one; drives retention.
    season = models.PositiveSmallIntegerField(null=True, blank=True, db_index=True)
    # Copied from the body so a hash can be checked without joining.
    sha256 = models.CharField(max_length=64)
    body = models.ForeignKey(
        "stats.RawBody", on_delete=models.PROTECT, related_name="responses"
    )
    fetched_at = models.DateTimeField()

    class Meta:
        """Model options."""

        ordering = ("-fetched_at", "-id")
        indexes = (models.Index(fields=["endpoint", "params_hash", "-fetched_at"]),)

    @override
    def __str__(self) -> str:
        """Return the endpoint and the start of the hash."""
        return f"{self.endpoint} {self.sha256[:12]}"
