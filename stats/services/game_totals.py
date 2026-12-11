"""Season totals taken from game results rather than from CFBD's season stats.

Points scored and allowed are not in CFBD's season stats, so the derived stats
that need them (points per game, scoring margin) read these totals. Three
pseudo-stats are defined per team season:

- ``game.games``: games counted
- ``game.points_for``: points the team scored in them
- ``game.points_against``: points the team allowed in them
- ``game.wins`` and ``game.losses``: games won and lost (a tie is neither)
- ``game.win_credit``: wins plus half a credit per tie, the numerator of
  win percentage
- ``game.opp_win_pct``: strength of schedule, the mean win percentage of the
  team's opponents, each taken without its game against the team. An opponent
  whose only counted game was the one against the team adds nothing.

A game counts when it is completed, not cancelled, has both scores and has
already kicked off at the read time. The Python path (``game_totals``) and the
SQL path (``game_total_subquery``) share ``counted_games`` so they agree.
"""

import logging
from collections import defaultdict
from collections.abc import Collection
from datetime import datetime

from django.db.models import (
    Avg,
    Case,
    Count,
    Expression,
    ExpressionWrapper,
    F,
    FloatField,
    OuterRef,
    Q,
    QuerySet,
    Subquery,
    Sum,
    Value,
    When,
)
from django.db.models.functions import NullIf
from django.utils import timezone

from stats.models import Game

logger = logging.getLogger(__name__)

GAMES_KEY = "game.games"
POINTS_FOR_KEY = "game.points_for"
POINTS_AGAINST_KEY = "game.points_against"
WINS_KEY = "game.wins"
LOSSES_KEY = "game.losses"
WIN_CREDIT_KEY = "game.win_credit"
OPP_WIN_PCT_KEY = "game.opp_win_pct"
GAME_KEYS = frozenset(
    {
        GAMES_KEY,
        POINTS_FOR_KEY,
        POINTS_AGAINST_KEY,
        WINS_KEY,
        LOSSES_KEY,
        WIN_CREDIT_KEY,
        OPP_WIN_PCT_KEY,
    }
)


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


def _won(team: object) -> Q:
    """Return the condition that ``team`` (a team season or reference) won."""
    return (Q(home_team_season=team) & Q(home_points__gt=F("away_points"))) | (
        Q(away_team_season=team) & Q(away_points__gt=F("home_points"))
    )


def _lost(team: object) -> Q:
    """Return the condition that ``team`` lost."""
    return (Q(home_team_season=team) & Q(home_points__lt=F("away_points"))) | (
        Q(away_team_season=team) & Q(away_points__lt=F("home_points"))
    )


def _credit(team: object) -> Case:
    """Return win credit for ``team``: 1 for a win, 0.5 for a tie, else 0."""
    return Case(
        When(_won(team), then=Value(1.0)),
        When(Q(home_points=F("away_points")), then=Value(0.5)),
        default=Value(0.0),
        output_field=FloatField(),
    )


def _collapse(games: QuerySet[Game], total: Expression) -> Subquery:
    """Collapse ``games`` to a single aggregate row (none when empty)."""
    # Grouping by a constant collapses the games to one row.
    row = (
        games.order_by()
        .annotate(_one=Value(1))
        .values("_one")
        .annotate(total=total)
        .values("total")[:1]
    )
    return Subquery(row, output_field=FloatField())


def _opponent_win_pct(outer: OuterRef) -> Subquery:
    """Return the mean win percentage of the outer team's opponents.

    For each of the team's games the opponent's record is taken from its other
    counted games (this game is excluded by id), so a team's own result never
    feeds its schedule strength. Opponents with no other game are skipped by
    ``Avg`` because their percentage is NULL.
    """
    mine = counted_games().filter(Q(home_team_season=outer) | Q(away_team_season=outer))
    opponent = Case(
        When(Q(home_team_season=outer), then=F("away_team_season_id")),
        default=F("home_team_season_id"),
    )
    their = OuterRef("_opp")
    others = (
        counted_games()
        .filter(Q(home_team_season=their) | Q(away_team_season=their))
        .exclude(pk=OuterRef("pk"))
    )
    credit = _collapse(others, Sum(_credit(their)))
    played = _collapse(others, Count("pk"))
    with_pct = mine.annotate(_opp=opponent).annotate(
        _pct=ExpressionWrapper(
            credit / NullIf(played, Value(0.0)), output_field=FloatField()
        )
    )
    return _collapse(with_pct, Avg("_pct"))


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
        case "game.wins":
            total = Sum(Case(When(_won(outer), then=1), default=0))
        case "game.losses":
            total = Sum(Case(When(_lost(outer), then=1), default=0))
        case "game.win_credit":
            total = Sum(_credit(outer))
        case "game.opp_win_pct":
            return _opponent_win_pct(outer)
        case _:
            raise KeyError(key)
    return _collapse(games, total)


def _credit_for(scored: int, allowed: int) -> float:
    """Return win credit for a result: 1 for a win, 0.5 for a tie, else 0."""
    if scored > allowed:
        return 1.0
    return 0.5 if scored == allowed else 0.0


def _opponent_win_pct_totals(
    rows: list[tuple[int, int, int, int, int]],
    team_ids: Collection[int] | None,
) -> dict[int, float]:
    """Return each team's strength of schedule from game ``rows``.

    ``rows`` holds ``(game id, home, away, home points, away points)`` and must
    include every counted game of every opponent of the wanted teams.
    """
    record: defaultdict[int, list[float]] = defaultdict(lambda: [0.0, 0.0])
    for _, home, away, home_points, away_points in rows:
        for team, scored, allowed in (
            (home, home_points, away_points),
            (away, away_points, home_points),
        ):
            record[team][0] += _credit_for(scored, allowed)
            record[team][1] += 1
    wanted = None if team_ids is None else set(team_ids)
    percentages: defaultdict[int, list[float]] = defaultdict(list)
    for _, home, away, home_points, away_points in rows:
        for team, opponent, scored, allowed in (
            (home, away, home_points, away_points),
            (away, home, away_points, home_points),
        ):
            if wanted is not None and team not in wanted:
                continue
            credit, played = record[opponent]
            if played < 2:
                continue
            # Take this game out of the opponent's record.
            their_credit = 1.0 - _credit_for(scored, allowed)
            percentages[team].append((credit - their_credit) / (played - 1))
    return {team: sum(vals) / len(vals) for team, vals in percentages.items()}


def game_totals(
    *,
    team_season_ids: Collection[int] | None = None,
    season_id: int | None = None,
    include_opponents: bool = False,
    as_of: datetime | None = None,
) -> dict[int, dict[str, float]]:
    """Return ``{team season id: {game key: total}}`` from counted games.

    Pass ``team_season_ids`` to read specific teams, or ``season_id`` for a
    whole season. Team seasons with no counted games are absent. The strength
    of schedule key is only computed when ``include_opponents`` is true, since
    it reads the opponents' games too. ``as_of`` counts only games that kicked
    off by then (default now).
    """
    games = counted_games(as_of)
    if team_season_ids is not None:
        games = games.filter(
            Q(home_team_season_id__in=team_season_ids)
            | Q(away_team_season_id__in=team_season_ids)
        )
    if season_id is not None:
        games = games.filter(season_id=season_id)
    totals: defaultdict[int, dict[str, float]] = defaultdict(
        lambda: {
            GAMES_KEY: 0.0,
            POINTS_FOR_KEY: 0.0,
            POINTS_AGAINST_KEY: 0.0,
            WINS_KEY: 0.0,
            LOSSES_KEY: 0.0,
            WIN_CREDIT_KEY: 0.0,
        }
    )
    rows = list(
        games.values_list(
            "pk",
            "home_team_season_id",
            "away_team_season_id",
            "home_points",
            "away_points",
        )
    )
    for _, home, away, home_points, away_points in rows:
        # The filters above guarantee both scores are present.
        scored_home, scored_away = home_points or 0, away_points or 0
        for team, scored, allowed in (
            (home, scored_home, scored_away),
            (away, scored_away, scored_home),
        ):
            bucket = totals[team]
            bucket[GAMES_KEY] += 1
            bucket[POINTS_FOR_KEY] += scored
            bucket[POINTS_AGAINST_KEY] += allowed
            bucket[WINS_KEY] += scored > allowed
            bucket[LOSSES_KEY] += scored < allowed
            bucket[WIN_CREDIT_KEY] += _credit_for(scored, allowed)
    wanted = set(team_season_ids) if team_season_ids is not None else None
    if include_opponents:
        opp_rows = rows
        if wanted is not None:
            # Read the opponents' other games, which the query above missed.
            opponents = {t for _, h, a, _, _ in rows for t in (h, a)}
            extra = counted_games().filter(
                Q(home_team_season_id__in=opponents)
                | Q(away_team_season_id__in=opponents)
            )
            opp_rows = list(
                extra.values_list(
                    "pk",
                    "home_team_season_id",
                    "away_team_season_id",
                    "home_points",
                    "away_points",
                )
            )
        typed = [(pk, h, a, hp or 0, ap or 0) for pk, h, a, hp, ap in opp_rows]
        for team, value in _opponent_win_pct_totals(typed, wanted).items():
            totals[team][OPP_WIN_PCT_KEY] = value
    if wanted is not None:
        # The game query also matched the opponents; keep only who was asked for.
        return {ts: v for ts, v in totals.items() if ts in wanted}
    return dict(totals)
