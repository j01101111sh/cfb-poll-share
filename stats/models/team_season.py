"""A team's place in one season: its conference and division."""

from typing import override

from django.db import models

from stats.models.conference import Classification, Conference
from stats.models.season import Season
from stats.models.team import Team


class TeamSeason(models.Model):
    """One row per team and season.

    Realignment is a new row's value, never an edit to an earlier season.
    ``conference`` is null for a team CFBD names no known conference for.
    """

    team = models.ForeignKey(
        Team, on_delete=models.PROTECT, related_name="team_seasons"
    )
    season = models.ForeignKey(
        Season, on_delete=models.PROTECT, related_name="team_seasons"
    )
    conference = models.ForeignKey(
        Conference,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="team_seasons",
    )
    classification = models.CharField(
        max_length=10, choices=list(Classification.choices)
    )

    class Meta:
        """Model options."""

        ordering = ("-season_id", "team__school")
        constraints = (
            models.UniqueConstraint(
                fields=["team", "season"], name="unique_team_season"
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the team and season."""
        return f"{self.team} {self.season}"
