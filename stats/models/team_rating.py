"""A computer rating (SP+, FPI, SRS, Elo) of one team, pinned to when it was seen."""

from typing import override

from django.db import models
from django.utils import timezone

from stats.models.game import SeasonType
from stats.models.season import Season
from stats.models.team_season import TeamSeason


class RatingSystem(models.TextChoices):
    """The computer ratings CFBD serves, which we store for comparison only."""

    SP = "sp", "SP+"
    FPI = "fpi", "FPI"
    SRS = "srs", "SRS"
    ELO = "elo", "Elo"


class TeamRating(models.Model):
    """One team's rating in one weekly snapshot.

    CFBD serves the latest value of each system with no history, so the weekly
    series is our own: each sync run stores a snapshot labelled with the week
    it was read in. A snapshot is written once and never updated, because a
    later read of the same week may already include games that came after.
    ``first_seen_at`` is when we stored it. ``available_from`` is the earliest
    moment a pick may use it; it equals ``first_seen_at`` since CFBD gives no
    publication time (ADR 0005). Rank is not stored: it is derived from the
    values, because only some systems publish one.
    """

    season = models.ForeignKey(
        Season, on_delete=models.PROTECT, related_name="team_ratings"
    )
    season_type = models.CharField(max_length=20, choices=list(SeasonType.choices))
    week = models.PositiveSmallIntegerField()
    system = models.CharField(max_length=10, choices=list(RatingSystem.choices))
    team_season = models.ForeignKey(
        TeamSeason, on_delete=models.PROTECT, related_name="ratings"
    )
    value = models.FloatField()
    first_seen_at = models.DateTimeField(default=timezone.now)
    available_from = models.DateTimeField(default=timezone.now)

    class Meta:
        """Model options."""

        ordering = ("-season_id", "system", "season_type", "week", "team_season_id")
        constraints = (
            models.UniqueConstraint(
                fields=["season", "season_type", "week", "system", "team_season"],
                name="unique_team_rating",
            ),
        )
        indexes = (
            models.Index(
                fields=["season", "system", "available_from"],
                name="team_rating_lookup",
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the system, week and team."""
        return (
            f"{self.get_system_display()} {self.season_id} {self.season_type} "
            f"week {self.week}: {self.team_season}"
        )
