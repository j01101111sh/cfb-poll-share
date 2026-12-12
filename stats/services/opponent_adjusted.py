"""Opponent-adjusted game stats, from an iterative ridge solve (ADR 0013).

A raw per-game number flatters a team that played a weak schedule. For one
metric (points, total yards, ...) each team-game is modelled as::

    y = mu + off[team] + def[opponent]

``mu`` is the mean over every game. Offense and defense are shrunk toward zero
by a ridge term of ``RIDGE_GAMES`` pseudo-games, so a team with one or two games
is pulled toward average instead of taking the whole result. The system is
solved by alternating updates, which converge because each step minimises a
convex penalised least-squares problem.

- ``adj_for`` = ``mu + off``: what the team scores against an average defense.
- ``adj_against`` = ``mu + def``: what an average offense scores against the
  team (lower is better).

Only games that kicked off strictly before ``before`` are read (games with no
kickoff time are dropped), so a later game can never reach a result. Nothing is
stored: values are worked out per season and cutoff, then cached by callers. No
CFBD calls.
"""

import logging
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from stats.models import TeamGameStat
from stats.services.game_totals import counted_games

logger = logging.getLogger(__name__)

# Pseudo-games of average performance added to every team's offense and defense.
RIDGE_GAMES: Final = 4.0
MAX_ITERATIONS: Final = 500
TOLERANCE: Final = 1e-7


@dataclass(frozen=True, slots=True)
class Metric:
    """One adjustable metric and the stat keys it produces."""

    name: str
    for_key: str
    against_key: str
    # Box-score stat key for yards metrics; None means game points.
    box_key: str | None


METRICS: Final[tuple[Metric, ...]] = (
    Metric("points", "team.adj_points_for", "team.adj_points_against", None),
    Metric(
        "total yards",
        "team.adj_yards_for",
        "team.adj_yards_against",
        "team.total_yards",
    ),
    Metric(
        "passing yards",
        "team.adj_passing_yards_for",
        "team.adj_passing_yards_against",
        "team.passing_yards",
    ),
    Metric(
        "rushing yards",
        "team.adj_rushing_yards_for",
        "team.adj_rushing_yards_against",
        "team.rushing_yards",
    ),
)

ADJUSTED_KEYS: Final = frozenset(
    key for metric in METRICS for key in (metric.for_key, metric.against_key)
)
_BY_KEY: Final = {
    key: metric for metric in METRICS for key in (metric.for_key, metric.against_key)
}


@dataclass(frozen=True, slots=True)
class Observation:
    """One team's number in one game: ``team`` produced ``value`` against ``opponent``."""

    team: int
    opponent: int
    value: float


@dataclass(frozen=True, slots=True)
class Solution:
    """Solved ratings: the league mean and each team's offense and defense."""

    mean: float
    offense: dict[int, float]
    defense: dict[int, float]
    iterations: int


def solve(
    observations: Sequence[Observation],
    *,
    ridge: float = RIDGE_GAMES,
    max_iterations: int = MAX_ITERATIONS,
    tolerance: float = TOLERANCE,
) -> Solution | None:
    """Solve the ridge model for ``observations``; None when there are none."""
    if not observations:
        return None
    mean = sum(o.value for o in observations) / len(observations)
    made: defaultdict[int, list[Observation]] = defaultdict(list)
    faced: defaultdict[int, list[Observation]] = defaultdict(list)
    for obs in observations:
        made[obs.team].append(obs)
        faced[obs.opponent].append(obs)
    teams = set(made) | set(faced)
    offense = dict.fromkeys(teams, 0.0)
    defense = dict.fromkeys(teams, 0.0)
    iterations = 0
    for _ in range(max_iterations):
        iterations += 1
        change = 0.0
        for team in teams:
            rows = made.get(team, ())
            new = sum(o.value - mean - defense[o.opponent] for o in rows) / (
                len(rows) + ridge
            )
            change = max(change, abs(new - offense[team]))
            offense[team] = new
        for team in teams:
            rows = faced.get(team, ())
            new = sum(o.value - mean - offense[o.team] for o in rows) / (
                len(rows) + ridge
            )
            change = max(change, abs(new - defense[team]))
            defense[team] = new
        if change < tolerance:
            break
    else:
        logger.warning(
            "Opponent-adjusted solve did not converge in %d passes", iterations
        )
    return Solution(mean, offense, defense, iterations)


def observations_for(
    metric: Metric, season_id: int, before: datetime | None
) -> list[Observation]:
    """Return every team-game of ``metric`` in the counted games before ``before``.

    The keys are team-season ids. A yards game needs the box score of both
    sides; a game missing either side's row is skipped.
    """
    games = counted_games().filter(season_id=season_id)
    if before is not None:
        # ``lt`` also drops games with no kickoff time, which cannot be placed.
        games = games.filter(start_date__lt=before)
    if metric.box_key is None:
        found: list[Observation] = []
        for home, away, home_points, away_points in games.values_list(
            "home_team_season_id",
            "away_team_season_id",
            "home_points",
            "away_points",
        ):
            found.append(Observation(home, away, float(home_points or 0)))
            found.append(Observation(away, home, float(away_points or 0)))
        return found
    sides: dict[int, tuple[int, int]] = {
        game_id: (home, away)
        for game_id, home, away in games.values_list(
            "pk", "home_team_season_id", "away_team_season_id"
        )
    }
    values: defaultdict[int, dict[int, float]] = defaultdict(dict)
    for game_id, team_season_id, value in TeamGameStat.objects.filter(
        game_id__in=sides.keys(), stat_definition__key=metric.box_key
    ).values_list("game_id", "team_season_id", "value"):
        values[game_id][team_season_id] = value
    observed: list[Observation] = []
    for game_id, (home, away) in sides.items():
        row = values.get(game_id, {})
        if home in row and away in row:
            observed.append(Observation(home, away, row[home]))
            observed.append(Observation(away, home, row[away]))
    return observed


def adjusted_team_stats(
    season_id: int, keys: Sequence[str] | None = None, *, before: datetime | None = None
) -> dict[int, dict[str, float]]:
    """Return ``{team season id: {stat key: value}}`` for the adjusted ``keys``.

    ``keys`` defaults to every adjusted stat. Each metric is solved once, however
    many of its keys are wanted. ``before`` counts only games that kicked off
    strictly before it.
    """
    wanted = set(ADJUSTED_KEYS if keys is None else keys) & ADJUSTED_KEYS
    result: defaultdict[int, dict[str, float]] = defaultdict(dict)
    for metric in METRICS:
        if not {metric.for_key, metric.against_key} & wanted:
            continue
        solution = solve(observations_for(metric, season_id, before))
        if solution is None:
            continue
        for team, rating in solution.offense.items():
            if metric.for_key in wanted:
                result[team][metric.for_key] = solution.mean + rating
        for team, rating in solution.defense.items():
            if metric.against_key in wanted:
                result[team][metric.against_key] = solution.mean + rating
    return dict(result)


def adjusted_stat_for(key: str) -> Callable[[int], dict[int, float]]:
    """Return a ``season -> {team season id: value}`` reader for one adjusted ``key``.

    This is the shape ``derived_sql`` hands to the database as constants.
    """
    if key not in _BY_KEY:
        raise KeyError(key)

    def read(season_id: int) -> dict[int, float]:
        """Return the stat for every team with a counted game this season."""
        return {
            team: values[key]
            for team, values in adjusted_team_stats(season_id, [key]).items()
            if key in values
        }

    return read
