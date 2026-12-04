"""A player's stable identity, with no team, position or class year."""

from typing import override

from django.db import models


class Player(models.Model):
    """A player, keyed by CFBD's id.

    CFBD ids are strings. Team, position, jersey and class year change from
    season to season, so they live on ``PlayerSeason``.
    """

    cfbd_id = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=200)

    class Meta:
        """Model options."""

        ordering = ("name",)

    @override
    def __str__(self) -> str:
        """Return the player's name."""
        return self.name
