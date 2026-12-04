"""One stat value for one team in one game."""

from typing import override

from django.db import models

from stats.models.game import Game
from stats.models.stat_definition import StatDefinition
from stats.models.team_season import TeamSeason


class TeamGameStat(models.Model):
    """A team's box-score value for one stat in one game (ADR 0005).

    A game's rows are replaced whenever that game is resynced, so a stat
    correction at CFBD flows through. Rows exist only for games that have been
    played: they describe what happened during the game, so a model may read a
    game's rows only for games that kicked off before the pick it is making.
    """

    game = models.ForeignKey(Game, on_delete=models.PROTECT, related_name="team_stats")
    team_season = models.ForeignKey(
        TeamSeason, on_delete=models.PROTECT, related_name="game_stats"
    )
    stat_definition = models.ForeignKey(
        StatDefinition, on_delete=models.PROTECT, related_name="team_game_stats"
    )
    value = models.FloatField()

    class Meta:
        """Model options and the natural key that syncs upsert on."""

        constraints = (
            models.UniqueConstraint(
                fields=["game", "team_season", "stat_definition"],
                name="unique_team_game_stat",
            ),
        )
        indexes = (
            # Game logs and trend charts read one stat for one team.
            models.Index(
                fields=["team_season", "stat_definition"],
                name="team_game_stat_log_idx",
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the game, team, stat key and value."""
        return (
            f"{self.game} {self.team_season.team} {self.stat_definition}: {self.value}"
        )
