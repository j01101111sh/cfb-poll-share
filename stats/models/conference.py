"""A conference, including the independents."""

from typing import override

from django.db import models


class Classification(models.TextChoices):
    """The division a team or conference plays in."""

    FBS = "fbs", "FBS"
    FCS = "fcs", "FCS"
    # Lower divisions, known only from the games they play against FBS and FCS.
    OTHER = "other", "Other"


class Conference(models.Model):
    """A conference as CFBD lists it, keyed by CFBD's id.

    Membership is never stored here: it lives on ``TeamSeason`` so realignment
    cannot rewrite past seasons.
    """

    cfbd_id = models.PositiveIntegerField(unique=True)
    name = models.CharField(max_length=100)
    short_name = models.CharField(max_length=100, blank=True)
    abbreviation = models.CharField(max_length=20, blank=True)
    # Blank when CFBD gives no (or an unrecognised) classification.
    classification = models.CharField(
        max_length=10, choices=list(Classification.choices), blank=True
    )

    class Meta:
        """Model options."""

        ordering = ("name",)

    @override
    def __str__(self) -> str:
        """Return the conference name."""
        return self.name
