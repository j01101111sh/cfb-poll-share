"""A player's place on one team's roster in one season."""

from typing import override

from django.db import models

from stats.models.player import Player
from stats.models.season import Season
from stats.models.team_season import TeamSeason


class PlayerSeason(models.Model):
    """One row per player, season and team.

    A transfer is a second row for the same player and season, or a row in a
    later season on a different team; the earlier row is kept.
    """

    player = models.ForeignKey(
        Player, on_delete=models.PROTECT, related_name="player_seasons"
    )
    season = models.ForeignKey(
        Season, on_delete=models.PROTECT, related_name="player_seasons"
    )
    team_season = models.ForeignKey(
        TeamSeason, on_delete=models.PROTECT, related_name="player_seasons"
    )
    # Positions are CFBD's abbreviations (QB, WR, ...); blank when unlisted.
    position = models.CharField(max_length=10, blank=True)
    # Null when CFBD lists no jersey number.
    jersey = models.PositiveSmallIntegerField(null=True, blank=True)
    # Years of eligibility used, 1 (freshman) to 4 or more; null if unlisted.
    class_year = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        """Model options."""

        ordering = ("-season_id", "player__name")
        constraints = (
            models.UniqueConstraint(
                fields=["player", "season", "team_season"],
                name="unique_player_season_team",
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the player, season and team."""
        return f"{self.player} {self.season} {self.team_season.team}"
