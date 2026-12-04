"""One stat value for one player in one game."""

from typing import override

from django.db import models

from stats.models.game import Game
from stats.models.player_season import PlayerSeason
from stats.models.stat_definition import StatDefinition


class PlayerGameStat(models.Model):
    """A player's box-score value for one stat in one game (ADR 0005).

    Replaced together with the rest of the game's rows when the game is
    resynced. The same lookahead rule as ``TeamGameStat`` applies.
    """

    game = models.ForeignKey(
        Game, on_delete=models.PROTECT, related_name="player_stats"
    )
    player_season = models.ForeignKey(
        PlayerSeason, on_delete=models.PROTECT, related_name="game_stats"
    )
    stat_definition = models.ForeignKey(
        StatDefinition, on_delete=models.PROTECT, related_name="player_game_stats"
    )
    value = models.FloatField()

    class Meta:
        """Model options and the natural key that syncs upsert on."""

        constraints = (
            models.UniqueConstraint(
                fields=["game", "player_season", "stat_definition"],
                name="unique_player_game_stat",
            ),
        )
        indexes = (
            # Game logs read one stat for one player.
            models.Index(
                fields=["player_season", "stat_definition"],
                name="player_game_stat_log_idx",
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the game, player, stat key and value."""
        return f"{self.game} {self.player_season.player} {self.stat_definition}: {self.value}"
