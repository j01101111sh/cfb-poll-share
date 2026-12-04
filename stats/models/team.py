"""A team's stable identity, with no conference or division."""

from typing import override

from django.contrib.postgres.indexes import GinIndex
from django.db import models


class Team(models.Model):
    """A school's football team, keyed by CFBD's id.

    Conference and division change over time, so they live on ``TeamSeason``.
    """

    cfbd_id = models.PositiveIntegerField(unique=True)
    school = models.CharField(max_length=100)
    mascot = models.CharField(max_length=100, blank=True)
    abbreviation = models.CharField(max_length=20, blank=True)
    # Hex colours as CFBD sends them, for example ``#bb0000``.
    color = models.CharField(max_length=9, blank=True)
    alternate_color = models.CharField(max_length=9, blank=True)
    # Other names the school goes by; used to match name-only CFBD rows.
    alternate_names = models.JSONField(default=list, blank=True)
    # Path of the downloaded logo under MEDIA_ROOT; blank until downloaded.
    logo_path = models.CharField(max_length=200, blank=True)

    class Meta:
        """Model options."""

        ordering = ("school",)
        # Serves the trigram search (E11-06); needs the pg_trgm extension.
        indexes = (
            GinIndex(
                fields=["school"], name="team_school_trgm", opclasses=["gin_trgm_ops"]
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the school name."""
        return self.school
