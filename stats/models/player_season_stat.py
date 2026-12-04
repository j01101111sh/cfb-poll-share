"""One stat value for one player on one team in one season."""

from typing import override

from django.db import models

from stats.models.player_season import PlayerSeason
from stats.models.stat_definition import StatDefinition


class PlayerSeasonStat(models.Model):
    """The latest synced value of a stat for a player season (ADR 0005).

    These are snapshots: a resync overwrites the value with CFBD's current
    season-to-date figure, so they include games played after any given
    kickoff. Predictive models must not read them for picks. Attempts, carries
    and receptions are ordinary rows here, so E6-02 reads qualifier inputs from
    the same table.
    """

    player_season = models.ForeignKey(
        PlayerSeason, on_delete=models.PROTECT, related_name="stats"
    )
    stat_definition = models.ForeignKey(
        StatDefinition, on_delete=models.PROTECT, related_name="player_season_stats"
    )
    value = models.FloatField()

    class Meta:
        """Model options and the natural key that syncs upsert on."""

        constraints = (
            models.UniqueConstraint(
                fields=["player_season", "stat_definition"],
                name="unique_player_season_stat",
            ),
        )
        indexes = (
            # Leaderboards sort one stat across every player in a season.
            models.Index(
                fields=["stat_definition", "value"], name="player_season_stat_rank_idx"
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the player season, stat key and value."""
        return f"{self.player_season} {self.stat_definition}: {self.value}"
