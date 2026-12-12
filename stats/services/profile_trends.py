"""Weekly series of a stat for a team or player (trend charts and game logs).

A series has one point per counted game, oldest first. A bye week has no point.
Each point carries the game's own value and the season to date through that
game. See ``profile_games`` for how a stat reads over several games and for the
no-lookahead rule: a game that starts after ``as_of`` is never in a series.

- ``game_value`` / ``game_total``: the stat in that game alone (for a derived
  stat, evaluated on that game's inputs; ``game_total`` is None).
- ``to_date_total``: running sum of an additive stat (None for derived stats).
- ``to_date_value``: the per-game average to date (additive) or the derived
  stat over the season to date.

A team costs 3 queries and a player 4, however many stats and games.
"""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime

from stats.models import StatDefinition
from stats.services.opponent_filter import OpponentFilter
from stats.services.profile_games import (
    GameLine,
    GameLog,
    Result,
    StatValue,
    Venue,
    load_player_log,
    load_team_log,
    summarize,
)


@dataclass(frozen=True, slots=True, kw_only=True)
class TrendPoint:
    """One game of a series."""

    game_id: int
    week: int
    start_date: datetime | None
    opponent: str
    venue: Venue
    result: Result
    game_value: float | None
    to_date_total: float | None
    to_date_value: float | None


@dataclass(frozen=True, slots=True, kw_only=True)
class StatTrend:
    """A stat's definition and its points, oldest game first."""

    stat: StatDefinition
    points: tuple[TrendPoint, ...]


def _point(
    line: GameLine, upto: list[GameLine], definition: StatDefinition, *, player: bool
) -> TrendPoint:
    """Build the point of ``line``, with the season to date through ``upto``."""
    in_game: StatValue = summarize([line], definition, player=player)
    to_date = summarize(upto, definition, player=player)
    return TrendPoint(
        game_id=line.game_id,
        week=line.week,
        start_date=line.start_date,
        opponent=line.opponent,
        venue=line.venue,
        result=line.result,
        game_value=in_game.value,
        to_date_total=to_date.total,
        to_date_value=to_date.value,
    )


def _build(log: GameLog) -> dict[str, StatTrend]:
    """Build every requested stat's series from ``log``."""
    player = log.entity == "player"
    trends: dict[str, StatTrend] = {}
    for definition in log.definitions:
        points = tuple(
            _point(line, list(log.lines[: index + 1]), definition, player=player)
            for index, line in enumerate(log.lines)
        )
        trends[definition.key] = StatTrend(stat=definition, points=points)
    return trends


def team_trends(
    team_season_id: int,
    stat_keys: Collection[str],
    *,
    as_of: datetime | None = None,
    opponents: OpponentFilter | None = None,
) -> dict[str, StatTrend]:
    """Return a weekly series of each stat for a team season, keyed by stat."""
    return _build(
        load_team_log(team_season_id, stat_keys, as_of=as_of, opponents=opponents)
    )


def player_trends(
    player_season_id: int,
    stat_keys: Collection[str],
    *,
    as_of: datetime | None = None,
) -> dict[str, StatTrend]:
    """Return a weekly series of each stat for a player season, keyed by stat."""
    return _build(load_player_log(player_season_id, stat_keys, as_of=as_of))
