"""One stat value for one team in one season."""

from typing import override

from django.db import models

from stats.models.stat_definition import StatDefinition
from stats.models.team_season import TeamSeason


class TeamSeasonStat(models.Model):
    """The latest synced value of a stat for a team season (ADR 0005).

    These are snapshots: a resync overwrites the value with CFBD's current
    figure, so they include games played after any given kickoff. Predictive
    models must not read them for picks. Derived stats are computed in code
    and never stored here.
    """

    team_season = models.ForeignKey(
        TeamSeason, on_delete=models.PROTECT, related_name="stats"
    )
    stat_definition = models.ForeignKey(
        StatDefinition, on_delete=models.PROTECT, related_name="team_season_stats"
    )
    value = models.FloatField()

    class Meta:
        """Model options and the natural key that syncs upsert on."""

        constraints = (
            models.UniqueConstraint(
                fields=["team_season", "stat_definition"],
                name="unique_team_season_stat",
            ),
        )
        indexes = (
            # Leaderboards sort one stat across every team in a season.
            models.Index(
                fields=["stat_definition", "value"], name="team_season_stat_rank_idx"
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the team season, stat key and value."""
        return f"{self.team_season} {self.stat_definition}: {self.value}"
