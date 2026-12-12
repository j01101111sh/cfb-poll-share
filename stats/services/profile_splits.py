"""Splits of a team's or player's game stats: venue, conference, and result.

Each split divides the counted games of one season and reads every requested
stat over each part (``profile_games.summarize`` describes the rules). Every
part is always present, with zero games and no values when nothing fits, so a
template can render a fixed grid.

- **Venue:** home, away and neutral (a neutral-site game is never home or away).
- **Conference:** conference games and non-conference games.
- **Result:** wins and losses. A tie has no part, so it is in neither.

A team costs 3 queries and a player 4, however many stats and games.
"""

from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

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


class SplitKind(StrEnum):
    """The way a split divides the games."""

    VENUE = "venue"
    CONFERENCE = "conference"
    RESULT = "result"


@dataclass(frozen=True, slots=True, kw_only=True)
class SplitRow:
    """One part of a split: its games and each stat's value over them."""

    key: str
    label: str
    games: int
    stats: dict[str, StatValue]


@dataclass(frozen=True, slots=True, kw_only=True)
class SplitGroup:
    """One split: its kind and its parts."""

    kind: SplitKind
    label: str
    rows: tuple[SplitRow, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class SplitTable:
    """Every split of one season, with the stats they report."""

    definitions: tuple[StatDefinition, ...]
    games: int
    groups: tuple[SplitGroup, ...]


type _Part = tuple[str, str, Callable[[GameLine], bool]]

_SPLITS: tuple[tuple[SplitKind, str, tuple[_Part, ...]], ...] = (
    (
        SplitKind.VENUE,
        "Venue",
        (
            ("home", "Home", lambda ln: ln.venue == Venue.HOME),
            ("away", "Away", lambda ln: ln.venue == Venue.AWAY),
            ("neutral", "Neutral", lambda ln: ln.venue == Venue.NEUTRAL),
        ),
    ),
    (
        SplitKind.CONFERENCE,
        "Opponent",
        (
            ("conference", "Conference", lambda ln: ln.conference_game),
            ("non_conference", "Non-conference", lambda ln: not ln.conference_game),
        ),
    ),
    (
        SplitKind.RESULT,
        "Result",
        (
            ("win", "Wins", lambda ln: ln.result == Result.WIN),
            ("loss", "Losses", lambda ln: ln.result == Result.LOSS),
        ),
    ),
)


def _build(log: GameLog) -> SplitTable:
    """Divide ``log`` into every split."""
    player = log.entity == "player"
    groups = []
    for kind, label, parts in _SPLITS:
        rows = []
        for key, part_label, matches in parts:
            lines = [ln for ln in log.lines if matches(ln)]
            rows.append(
                SplitRow(
                    key=key,
                    label=part_label,
                    games=len(lines),
                    stats={
                        d.key: summarize(lines, d, player=player)
                        for d in log.definitions
                    },
                )
            )
        groups.append(SplitGroup(kind=kind, label=label, rows=tuple(rows)))
    return SplitTable(
        definitions=log.definitions, games=len(log.lines), groups=tuple(groups)
    )


def team_splits(
    team_season_id: int,
    stat_keys: Collection[str],
    *,
    as_of: datetime | None = None,
    opponents: OpponentFilter | None = None,
) -> SplitTable:
    """Return the splits of a team season for ``stat_keys``."""
    return _build(
        load_team_log(team_season_id, stat_keys, as_of=as_of, opponents=opponents)
    )


def player_splits(
    player_season_id: int,
    stat_keys: Collection[str],
    *,
    as_of: datetime | None = None,
) -> SplitTable:
    """Return the splits of a player season for ``stat_keys``."""
    return _build(load_player_log(player_season_id, stat_keys, as_of=as_of))
