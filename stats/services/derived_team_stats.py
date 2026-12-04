"""Derived team stats, computed from stored season values.

Nothing here is stored. Each key matches a ``StatDefinition`` with
``is_derived=True``. A stat is omitted when an input is missing or a divisor
is zero, so callers never see a made-up zero.

Points scored and allowed (and so scoring margin) are not in CFBD's season
stats; they come from game results (E5-05) and are not derived here.
"""

import logging
from collections.abc import Callable, Mapping

from stats.models import TeamSeasonStat

logger = logging.getLogger(__name__)

type Values = Mapping[str, float]


def _ratio(values: Values, numerator: str, denominator: str) -> float | None:
    """Return ``numerator / denominator``, or None if unavailable."""
    top, bottom = values.get(numerator), values.get(denominator)
    if top is None or bottom is None or bottom == 0:
        return None
    return top / bottom


def _per_game(numerator: str) -> Callable[[Values], float | None]:
    """Build a calculation that divides ``numerator`` by games played."""

    def calc(values: Values) -> float | None:
        """Return the per-game figure."""
        return _ratio(values, numerator, "team.games")

    return calc


def _takeaways(values: Values) -> float | None:
    """Return interceptions plus fumble recoveries."""
    interceptions = values.get("team.interceptions")
    recovered = values.get("team.fumbles_recovered")
    if interceptions is None or recovered is None:
        return None
    return interceptions + recovered


def _turnover_margin(values: Values) -> float | None:
    """Return takeaways minus turnovers lost."""
    takeaways, lost = _takeaways(values), values.get("team.turnovers_lost")
    if takeaways is None or lost is None:
        return None
    return takeaways - lost


def _turnover_margin_per_game(values: Values) -> float | None:
    """Return the turnover margin per game."""
    margin, games = _turnover_margin(values), values.get("team.games")
    if margin is None or games is None or games == 0:
        return None
    return margin / games


CALCULATIONS: dict[str, Callable[[Values], float | None]] = {
    "team.total_yards_per_game": _per_game("team.total_yards"),
    "team.passing_yards_per_game": _per_game("team.passing_yards"),
    "team.rushing_yards_per_game": _per_game("team.rushing_yards"),
    "team.total_yards_allowed_per_game": _per_game("team.total_yards_allowed"),
    "team.passing_yards_allowed_per_game": _per_game("team.passing_yards_allowed"),
    "team.rushing_yards_allowed_per_game": _per_game("team.rushing_yards_allowed"),
    "team.sacks_per_game": _per_game("team.sacks"),
    "team.penalty_yards_per_game": _per_game("team.penalty_yards"),
    "team.yards_per_play": lambda v: _ratio(v, "team.total_yards", "team.off_plays"),
    "team.yards_per_play_allowed": lambda v: _ratio(
        v, "team.total_yards_allowed", "team.def_plays"
    ),
    "team.takeaways": _takeaways,
    "team.turnover_margin": _turnover_margin,
    "team.turnover_margin_per_game": _turnover_margin_per_game,
    "team.third_down_rate": lambda v: _ratio(
        v, "team.third_down_conversions", "team.third_downs"
    ),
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
    return {**stored, **derive_team_stats(stored)}
