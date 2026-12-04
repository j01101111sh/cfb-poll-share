"""Whether the CFBD monthly quota is spent."""

from typing import Self, override

from django.db import models


class CfbdQuotaState(models.Model):
    """The single row that remembers a 429 from CFBD until the quota resets.

    It lives in the database, not the cache, so a worker restart or a cache
    flush cannot make the client start calling a spent quota again.
    """

    SINGLETON_ID = 1

    exhausted_until = models.DateTimeField(null=True, blank=True)
    marked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        """Model options."""

        verbose_name = "CFBD quota state"
        verbose_name_plural = "CFBD quota state"

    @override
    def __str__(self) -> str:
        """Return a short description of the state."""
        if self.exhausted_until is None:
            return "CFBD quota available"
        return f"CFBD quota exhausted until {self.exhausted_until:%Y-%m-%d %H:%M} UTC"

    @classmethod
    def load(cls) -> Self:
        """Return the single row, creating it on first use."""
        row, _ = cls.objects.get_or_create(pk=cls.SINGLETON_ID)
        return row
