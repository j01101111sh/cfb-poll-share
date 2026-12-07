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

from stats.models import TeamSeasonStat
from stats.services.game_totals import (
    GAMES_KEY,
    POINTS_AGAINST_KEY,
    POINTS_FOR_KEY,
    game_totals,
)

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
    "team.takeaways": _TAKEAWAYS,
    "team.turnover_margin": _TURNOVER_MARGIN,
    "team.turnover_margin_per_game": Ratio(_TURNOVER_MARGIN, Stored("team.games")),
    "team.third_down_rate": Ratio(
        Stored("team.third_down_conversions"), Stored("team.third_downs")
    ),
}

# Net stats: the side of an offense/defense pair that is better when higher,
# minus the other side. ``(name, better, worse)``. For most pairs that is the
# offense minus what the defense allows; for stuff rate and havoc the defense
# side is the "better when higher" one, so those read "created minus suffered".
# Total PPA, play and drive counts are volumes, not efficiencies, so they have
# no net version. Third-down rate has no defensive counterpart.
NET_PAIRS: tuple[tuple[str, str, str], ...] = (
    ("ppa", "team.off_ppa", "team.def_ppa"),
    ("success_rate", "team.off_success_rate", "team.def_success_rate"),
    ("explosiveness", "team.off_explosiveness", "team.def_explosiveness"),
    ("power_success", "team.off_power_success", "team.def_power_success"),
    ("stuff_rate", "team.def_stuff_rate", "team.off_stuff_rate"),
    ("line_yards", "team.off_line_yards", "team.def_line_yards"),
    (
        "second_level_yards",
        "team.off_second_level_yards",
        "team.def_second_level_yards",
    ),
    ("open_field_yards", "team.off_open_field_yards", "team.def_open_field_yards"),
    (
        "points_per_opportunity",
        "team.off_points_per_opportunity",
        "team.def_points_per_opportunity",
    ),
    (
        "avg_field_position",
        "team.off_avg_field_position",
        "team.def_avg_field_position",
    ),
    (
        "standard_downs_ppa",
        "team.off_standard_downs_ppa",
        "team.def_standard_downs_ppa",
    ),
    (
        "standard_downs_success_rate",
        "team.off_standard_downs_success_rate",
        "team.def_standard_downs_success_rate",
    ),
    ("passing_downs_ppa", "team.off_passing_downs_ppa", "team.def_passing_downs_ppa"),
    (
        "passing_downs_success_rate",
        "team.off_passing_downs_success_rate",
        "team.def_passing_downs_success_rate",
    ),
    ("rushing_ppa", "team.off_rushing_ppa", "team.def_rushing_ppa"),
    (
        "rushing_success_rate",
        "team.off_rushing_success_rate",
        "team.def_rushing_success_rate",
    ),
    (
        "rushing_explosiveness",
        "team.off_rushing_explosiveness",
        "team.def_rushing_explosiveness",
    ),
    ("passing_ppa", "team.off_passing_ppa", "team.def_passing_ppa"),
    (
        "passing_success_rate",
        "team.off_passing_success_rate",
        "team.def_passing_success_rate",
    ),
    (
        "passing_explosiveness",
        "team.off_passing_explosiveness",
        "team.def_passing_explosiveness",
    ),
    ("havoc_total", "team.def_havoc_total", "team.off_havoc_total"),
    ("havoc_front_seven", "team.def_havoc_front_seven", "team.off_havoc_front_seven"),
    ("havoc_db", "team.def_havoc_db", "team.off_havoc_db"),
    ("yards_per_play", "team.yards_per_play", "team.yards_per_play_allowed"),
)


def _operand(key: str) -> Expr:
    """Return the expression for ``key``: its own formula if derived, else a read."""
    return EXPRESSIONS.get(key) or Stored(key)


# Every net value is higher-is-better. A missing input on either side makes it
# missing (never zero), by the same rule as every other derived stat.
EXPRESSIONS.update(
    {
        f"team.net_{name}": Diff(_operand(better), _operand(worse))
        for name, better, worse in NET_PAIRS
    }
)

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
        **game_totals(team_season_ids=[team_season_id]).get(team_season_id, {}),
    }
    return {**inputs, **derive_team_stats(inputs)}
