"""Season totals taken from game results rather than from CFBD's season stats.

Points scored and allowed are not in CFBD's season stats, so the derived stats
that need them (points per game, scoring margin) read these totals. Three
pseudo-stats are defined per team season:

- ``game.games``: games counted
- ``game.points_for``: points the team scored in them
- ``game.points_against``: points the team allowed in them

A game counts when it is completed, not cancelled, has both scores and has
already kicked off at the read time. The Python path (``game_totals``) and the
SQL path (``game_total_subquery``) share ``counted_games`` so they agree.
"""

import logging
from collections import defaultdict
from collections.abc import Collection
from datetime import datetime

from django.db.models import (
    Case,
    Count,
    FloatField,
    OuterRef,
    Q,
    QuerySet,
    Subquery,
    Sum,
    Value,
    When,
)
from django.utils import timezone

from stats.models import Game

logger = logging.getLogger(__name__)

GAMES_KEY = "game.games"
POINTS_FOR_KEY = "game.points_for"
POINTS_AGAINST_KEY = "game.points_against"
GAME_KEYS = frozenset({GAMES_KEY, POINTS_FOR_KEY, POINTS_AGAINST_KEY})


def counted_games(as_of: datetime | None = None) -> QuerySet[Game]:
    """Return the games whose results count, as of ``as_of`` (default now).

    Cancelled games, games missing a score and games that have not kicked off
    are left out, so a result can never appear before its game started.
    """
    now = as_of or timezone.now()
    return Game.objects.filter(
        Q(start_date__lte=now) | Q(start_date__isnull=True),
        completed=True,
        cancelled=False,
        home_points__isnull=False,
        away_points__isnull=False,
    )


def game_total_subquery(key: str, team_season: str) -> Subquery:
    """Return a scalar subquery for game total ``key`` of the outer team season.

    ``team_season`` is the outer row's path to its ``TeamSeason`` id. The
    result is NULL when the team season has no counted games.
    """
    outer = OuterRef(team_season)
    is_home = Q(home_team_season=outer)
    games = counted_games().filter(is_home | Q(away_team_season=outer))
    match key:
        case "game.games":
            total = Count("pk")
        case "game.points_for":
            total = Sum(Case(When(is_home, then="home_points"), default="away_points"))
        case "game.points_against":
            total = Sum(Case(When(is_home, then="away_points"), default="home_points"))
        case _:
            raise KeyError(key)
    # Grouping by a constant collapses the games to one row (none when empty).
    row = (
        games.order_by()
        .annotate(_one=Value(1))
        .values("_one")
        .annotate(total=total)
        .values("total")[:1]
    )
    return Subquery(row, output_field=FloatField())


def game_totals(
    *,
    team_season_ids: Collection[int] | None = None,
    season_id: int | None = None,
) -> dict[int, dict[str, float]]:
    """Return ``{team season id: {game key: total}}`` from counted games.

    Pass ``team_season_ids`` to read specific teams, or ``season_id`` for a
    whole season. Team seasons with no counted games are absent.
    """
    games = counted_games()
    if team_season_ids is not None:
        games = games.filter(
            Q(home_team_season_id__in=team_season_ids)
            | Q(away_team_season_id__in=team_season_ids)
        )
    if season_id is not None:
        games = games.filter(season_id=season_id)
    totals: defaultdict[int, dict[str, float]] = defaultdict(
        lambda: {GAMES_KEY: 0.0, POINTS_FOR_KEY: 0.0, POINTS_AGAINST_KEY: 0.0}
    )
    rows = games.values_list(
        "home_team_season_id", "away_team_season_id", "home_points", "away_points"
    )
    for home, away, home_points, away_points in rows:
        # The filters above guarantee both scores are present.
        for team, scored, allowed in (
            (home, home_points, away_points),
            (away, away_points, home_points),
        ):
            bucket = totals[team]
            bucket[GAMES_KEY] += 1
            bucket[POINTS_FOR_KEY] += scored or 0
            bucket[POINTS_AGAINST_KEY] += allowed or 0
    if team_season_ids is not None:
        # The game query also matched the opponents; keep only who was asked for.
        wanted = set(team_season_ids)
        return {ts: v for ts, v in totals.items() if ts in wanted}
    return dict(totals)
