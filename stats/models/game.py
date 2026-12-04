"""A scheduled or played game, with its kickoff in UTC."""

from typing import override

from django.db import models

from stats.models.season import Season
from stats.models.team_season import TeamSeason


class SeasonType(models.TextChoices):
    """The part of the season a game belongs to, as CFBD names it."""

    REGULAR = "regular", "Regular season"
    POSTSEASON = "postseason", "Postseason"


class Game(models.Model):
    """One game, keyed by CFBD's id.

    Both sides link to a ``TeamSeason``, including lower-division opponents,
    which have ``classification='other'``. ``start_date`` is an aware UTC
    datetime; when ``start_time_tbd`` is true CFBD's time of day is a
    placeholder and only the date is meaningful.
    """

    cfbd_id = models.PositiveBigIntegerField(unique=True)
    season = models.ForeignKey(Season, on_delete=models.PROTECT, related_name="games")
    week = models.PositiveSmallIntegerField()
    season_type = models.CharField(max_length=20, choices=list(SeasonType.choices))
    start_date = models.DateTimeField(null=True, blank=True, db_index=True)
    start_time_tbd = models.BooleanField(default=False)
    neutral_site = models.BooleanField(default=False)
    conference_game = models.BooleanField(default=False)
    home_team_season = models.ForeignKey(
        TeamSeason, on_delete=models.PROTECT, related_name="home_games"
    )
    away_team_season = models.ForeignKey(
        TeamSeason, on_delete=models.PROTECT, related_name="away_games"
    )
    home_points = models.PositiveSmallIntegerField(null=True, blank=True)
    away_points = models.PositiveSmallIntegerField(null=True, blank=True)
    completed = models.BooleanField(default=False)
    # Flags for the lock scheduler to act on (E8-06).
    cancelled = models.BooleanField(default=False)
    # True when a stored, unfinished game was absent from the latest feed.
    missing_from_feed = models.BooleanField(default=False)

    class Meta:
        """Model options."""

        ordering = ("start_date", "cfbd_id")
        indexes = (models.Index(fields=["season", "season_type", "week"]),)

    @override
    def __str__(self) -> str:
        """Return the game's CFBD id and teams."""
        return f"{self.away_team_season.team} at {self.home_team_season.team}"
