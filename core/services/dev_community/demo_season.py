"""Which season and games the community seed builds on.

Everything is read from the warehouse, so the seed works on the small synthetic
sample and on a full snapshot alike: it picks teams and games that exist
instead of naming them.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from django.db.models import Count

from stats.models import Game, Season, TeamGameStat, TeamSeason

# A model is made this long before the season's first kickoff.
MODEL_LEAD = timedelta(days=7)
# A pick is made this long before the first kickoff of its week.
PICK_LEAD = timedelta(days=1)
# Seeded models pick at most this many games, so a full snapshot stays quick.
MAX_PICK_GAMES = 120


class NoDemoSeasonError(Exception):
    """The warehouse has no season with finished games to build demo content on."""


@dataclass(frozen=True, slots=True)
class DemoSeason:
    """The season the demo content is built on."""

    year: int
    first_kickoff: datetime


def pick_season() -> DemoSeason:
    """Return the newest season that has finished games with a kickoff time.

    Raises:
        NoDemoSeasonError: If there is none; seed the warehouse first.
    """
    row = (
        Season.objects.filter(
            games__completed=True,
            games__start_date__isnull=False,
            games__home_points__isnull=False,
        )
        .annotate(played=Count("games"))
        .order_by("-year")
        .first()
    )
    if row is None:
        raise NoDemoSeasonError(
            "The database has no finished games. Run seed_dev_data first."
        )
    first = (
        Game.objects.filter(season=row, start_date__isnull=False)
        .order_by("start_date")
        .values_list("start_date", flat=True)
        .first()
    )
    if first is None:  # pragma: no cover  # the filter above guarantees a game
        raise NoDemoSeasonError("The season has no kickoff times.")
    return DemoSeason(year=row.pk, first_kickoff=first)


def played_games(season: DemoSeason) -> list[Game]:
    """Return the season's finished games between two teams, oldest first."""
    return list(
        Game.objects.filter(
            season_id=season.year,
            completed=True,
            cancelled=False,
            start_date__isnull=False,
            home_points__isnull=False,
            away_points__isnull=False,
        )
        .select_related("home_team_season__team", "away_team_season__team")
        .order_by("start_date", "cfbd_id")
    )


def fbs_team_seasons(season: DemoSeason) -> list[TeamSeason]:
    """Return the season's FBS teams ordered by school name."""
    return list(
        TeamSeason.objects.filter(season_id=season.year, classification="fbs")
        .select_related("team")
        .order_by("team__school")
    )


def has_box_scores(season: DemoSeason) -> bool:
    """Return whether any game of the season has per-game team stats."""
    return TeamGameStat.objects.filter(game__season_id=season.year).exists()


def has_only_synthetic_box_scores(season: DemoSeason, synthetic_key: str) -> bool:
    """Return whether the season's only per-game stat is the synthetic one."""
    keys = set(
        TeamGameStat.objects.filter(game__season_id=season.year)
        .values_list("stat_definition__key", flat=True)
        .distinct()
    )
    return keys == {synthetic_key}
