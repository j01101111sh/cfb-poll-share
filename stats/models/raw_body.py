"""The gzip-compressed bytes of CFBD response bodies, one row per distinct body."""

from typing import override

from django.db import models


class RawBody(models.Model):
    """One distinct CFBD response body, stored once however often it came back.

    Bodies live in their own table so listing ``RawResponse`` rows (the ops
    pages, retention) never reads them. ``RawResponse.body`` points here, and an
    unchanged resync points at the row that already exists.
    """

    # Hex SHA-256 of the uncompressed body bytes.
    sha256 = models.CharField(max_length=64, unique=True)
    body_gz = models.BinaryField()
    # Size before compression, to report the compression ratio.
    raw_bytes = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    @override
    def __str__(self) -> str:
        """Return the start of the hash."""
        return f"RawBody {self.sha256[:12]}"
