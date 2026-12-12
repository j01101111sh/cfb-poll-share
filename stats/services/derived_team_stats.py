"""Derived team stats, computed from stored season values.

Nothing here is stored. Each key matches a ``StatDefinition`` with
``is_derived=True``. A stat is omitted when an input is missing or a divisor
is zero, so callers never see a made-up zero.

Points scored and allowed (and so scoring margin) are not in CFBD's season
stats; they are read as ``game.*`` inputs, totalled from game results by
``game_totals``.
"""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import partial

from stats.models import TeamSeason, TeamSeasonStat
from stats.services.conference_strength import (
    CONFERENCE_STRENGTH_KEY,
    team_conference_strength,
)
from stats.services.game_totals import (
    GAMES_KEY,
    LOSSES_KEY,
    OPP_WIN_PCT_KEY,
    POINTS_AGAINST_KEY,
    POINTS_FOR_KEY,
    WIN_CREDIT_KEY,
    WINS_KEY,
    game_totals,
)
from stats.services.strength_of_record import SOR_KEY, strength_of_record

logger = logging.getLogger(__name__)

type Values = Mapping[str, float]


@dataclass(frozen=True, slots=True)
class Stored:
    """A stored stat, read by key."""

    key: str


@dataclass(frozen=True, slots=True)
class Sum:
    """The sum of two expressions."""

    left: Expr
    right: Expr


@dataclass(frozen=True, slots=True)
class Diff:
    """The first expression minus the second."""

    left: Expr
    right: Expr


@dataclass(frozen=True, slots=True)
class Ratio:
    """The first expression divided by the second."""

    numerator: Expr
    denominator: Expr


type Expr = Stored | Sum | Diff | Ratio


def evaluate(expr: Expr, values: Values) -> float | None:
    """Evaluate ``expr`` over ``values``; None when an input is missing or a divisor is zero."""
    match expr:
        case Stored(key):
            return values.get(key)
        case Sum(left, right) | Diff(left, right):
            a, b = evaluate(left, values), evaluate(right, values)
            if a is None or b is None:
                return None
            return a + b if isinstance(expr, Sum) else a - b
        case Ratio(numerator, denominator):
            top, bottom = (
                evaluate(numerator, values),
                evaluate(denominator, values),
            )
            if top is None or bottom is None or bottom == 0:
                return None
            return top / bottom


def input_keys(expr: Expr) -> set[str]:
    """Return the stored stat keys ``expr`` reads."""
    match expr:
        case Stored(key):
            return {key}
        case Sum(a, b) | Diff(a, b) | Ratio(a, b):
            return input_keys(a) | input_keys(b)


def _per_game(key: str) -> Expr:
    """Build the expression that divides a stored stat by games played."""
    return Ratio(Stored(key), Stored("team.games"))


_POINT_MARGIN = Diff(Stored(POINTS_FOR_KEY), Stored(POINTS_AGAINST_KEY))
_TAKEAWAYS = Sum(Stored("team.interceptions"), Stored("team.fumbles_recovered"))
_TURNOVER_MARGIN = Diff(_TAKEAWAYS, Stored("team.turnovers_lost"))

# The single definition of each derived stat. The leaderboard turns the same
# expressions into SQL, so the Python and SQL results cannot drift apart.
EXPRESSIONS: dict[str, Expr] = {
    "team.wins": Stored(WINS_KEY),
    "team.losses": Stored(LOSSES_KEY),
    "team.win_pct": Ratio(Stored(WIN_CREDIT_KEY), Stored(GAMES_KEY)),
    "team.strength_of_schedule": Stored(OPP_WIN_PCT_KEY),
    "team.points_per_game": Ratio(Stored(POINTS_FOR_KEY), Stored(GAMES_KEY)),
    "team.points_allowed_per_game": Ratio(
        Stored(POINTS_AGAINST_KEY), Stored(GAMES_KEY)
    ),
    "team.scoring_margin": Ratio(_POINT_MARGIN, Stored(GAMES_KEY)),
    "team.total_yards_per_game": _per_game("team.total_yards"),
    "team.passing_yards_per_game": _per_game("team.passing_yards"),
    "team.rushing_yards_per_game": _per_game("team.rushing_yards"),
    "team.total_yards_allowed_per_game": _per_game("team.total_yards_allowed"),
    "team.passing_yards_allowed_per_game": _per_game("team.passing_yards_allowed"),
    "team.rushing_yards_allowed_per_game": _per_game("team.rushing_yards_allowed"),
    "team.sacks_per_game": _per_game("team.sacks"),
    "team.penalty_yards_per_game": _per_game("team.penalty_yards"),
    "team.yards_per_play": Ratio(Stored("team.total_yards"), Stored("team.off_plays")),
    "team.yards_per_play_allowed": Ratio(
        Stored("team.total_yards_allowed"), Stored("team.def_plays")
    ),
    "team.kick_return_average": Ratio(
        Stored("team.kick_return_yards"), Stored("team.kick_returns")
    ),
    "team.punt_return_average": Ratio(
        Stored("team.punt_return_yards"), Stored("team.punt_returns")
    ),
    "team.takeaways": _TAKEAWAYS,
    "team.turnover_margin": _TURNOVER_MARGIN,
    "team.turnover_margin_per_game": Ratio(_TURNOVER_MARGIN, Stored("team.games")),
    "team.third_down_rate": Ratio(
        Stored("team.third_down_conversions"), Stored("team.third_downs")
    ),
}

# Net efficiency stats: what a team does minus what it allows, so higher is
# always better. Each entry is (net key, "plus" input, "minus" input). Havoc
# and stuff rate are written the other way round because the defensive side is
# the good one: havoc created minus havoc allowed. Volume stats (total PPA) and
# stats with no allowed counterpart (third-down rate) have no net version.
_NET_PAIRS: tuple[tuple[str, Expr, Expr], ...] = (
    *(
        (f"team.net_{name}", Stored(f"team.off_{name}"), Stored(f"team.def_{name}"))
        for name in (
            "ppa",
            "success_rate",
            "explosiveness",
            "power_success",
            "line_yards",
            "second_level_yards",
            "open_field_yards",
            "points_per_opportunity",
            "avg_field_position",
            "standard_downs_ppa",
            "standard_downs_success_rate",
            "passing_downs_ppa",
            "passing_downs_success_rate",
            "rushing_ppa",
            "rushing_success_rate",
            "rushing_explosiveness",
            "passing_ppa",
            "passing_success_rate",
            "passing_explosiveness",
        )
    ),
    ("team.net_havoc", Stored("team.def_havoc_total"), Stored("team.off_havoc_total")),
    (
        "team.net_havoc_front_seven",
        Stored("team.def_havoc_front_seven"),
        Stored("team.off_havoc_front_seven"),
    ),
    ("team.net_havoc_db", Stored("team.def_havoc_db"), Stored("team.off_havoc_db")),
    (
        "team.net_stuff_rate",
        Stored("team.def_stuff_rate"),
        Stored("team.off_stuff_rate"),
    ),
    (
        "team.net_yards_per_play",
        EXPRESSIONS["team.yards_per_play"],
        EXPRESSIONS["team.yards_per_play_allowed"],
    ),
)
EXPRESSIONS.update({key: Diff(plus, minus) for key, plus, minus in _NET_PAIRS})

CALCULATIONS: dict[str, Callable[[Values], float | None]] = {
    key: partial(evaluate, expr) for key, expr in EXPRESSIONS.items()
}


def derive_team_stats(values: Values) -> dict[str, float]:
    """Return every derived stat computable from ``values`` (keyed by stat key)."""
    derived: dict[str, float] = {}
    for key, calculate in CALCULATIONS.items():
        result = calculate(values)
        if result is not None:
            derived[key] = result
    return derived


def team_season_values(team_season_id: int) -> dict[str, float]:
    """Return a team season's stored stats plus its derived stats, by key."""
    stored = {
        row.stat_definition.key: row.value
        for row in TeamSeasonStat.objects.filter(
            team_season_id=team_season_id
        ).select_related("stat_definition")
    }
    inputs = {
        **stored,
        **game_totals(team_season_ids=[team_season_id], include_opponents=True).get(
            team_season_id, {}
        ),
    }
    values = {**inputs, **derive_team_stats(inputs)}
    team_season = TeamSeason.objects.filter(pk=team_season_id).first()
    if team_season is not None:
        record = strength_of_record(team_season.season_id).get(team_season_id)
        if record is not None:
            values[SOR_KEY] = record
        strength = team_conference_strength(team_season.season_id).get(team_season_id)
        if strength is not None:
            values[CONFERENCE_STRENGTH_KEY] = strength
    return values
