"""A college football season, keyed by its year."""

from typing import override

from django.db import models


class Season(models.Model):
    """One season. The primary key is the year, so ``Season(2026)`` is 2026."""

    year = models.PositiveSmallIntegerField(primary_key=True)

    class Meta:
        """Model options."""

        ordering = ("-year",)

    @override
    def __str__(self) -> str:
        """Return the year."""
        return str(self.year)
