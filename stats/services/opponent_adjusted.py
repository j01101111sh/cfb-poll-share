"""Opponent-adjusted game stats, from an iterative ridge solve (ADR 0013).

A raw per-game number flatters a team that played a weak schedule. For one
metric (points, total yards, ...) each team-game is modelled as::

    y = mu + off[team] + def[opponent] (+ home * side)

``mu`` is the mean over every game. Offense and defense are shrunk toward zero
by a ridge term of ``RIDGE_GAMES`` pseudo-games, so a team with one or two games
is pulled toward average instead of taking the whole result. The system is
solved by alternating updates, which converge because each step minimises a
convex penalised least-squares problem.

With the home-field option (off by default, ADR 0017) ``side`` is +1 at home,
-1 away and 0 at a neutral site, and ``home`` is fitted from the same games,
without a ridge penalty.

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
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from stats.models import TeamGameStat
from stats.services.game_totals import counted_games
from stats.services.opponent_adjusted_options import (
    DEFAULT_OPTIONS,
    RIDGE_GAMES,
    AdjustOptions,
)

logger = logging.getLogger(__name__)

MAX_ITERATIONS: Final = 500
TOLERANCE: Final = 1e-7


@dataclass(frozen=True, slots=True)
class Metric:
    """One adjustable metric and the stat keys it produces."""

    name: str
    for_key: str
    against_key: str
    # Box-score stat key the metric reads; None means game points.
    box_key: str | None
    # Box-score key to divide by, for a per-play rate.
    per_key: str | None = None

    @property
    def inputs(self) -> tuple[str, ...]:
        """Return the box-score keys the metric needs from both teams."""
        return tuple(key for key in (self.box_key, self.per_key) if key is not None)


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
    Metric(
        "yards per play",
        "team.adj_yards_per_play_for",
        "team.adj_yards_per_play_against",
        "team.total_yards",
        "team.off_plays",
    ),
    Metric(
        "success rate",
        "team.adj_success_rate_for",
        "team.adj_success_rate_against",
        "team.off_successful_plays",
        "team.off_plays",
    ),
    Metric(
        "PPA per play",
        "team.adj_ppa_for",
        "team.adj_ppa_against",
        "team.off_total_ppa",
        "team.off_plays",
    ),
    # A team's own turnovers are the ones it lost; its opponents' are forced.
    Metric(
        "turnovers",
        "team.adj_turnovers_lost",
        "team.adj_turnovers_forced",
        "team.turnovers_lost",
    ),
    # A team's own sacks are the ones its defense made.
    Metric("sacks", "team.adj_sacks", "team.adj_sacks_allowed", "team.sacks"),
    Metric(
        "first downs",
        "team.adj_first_downs_for",
        "team.adj_first_downs_against",
        "team.first_downs",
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
    # +1 at home, -1 away, 0 at a neutral site.
    side: int = 0


@dataclass(frozen=True, slots=True)
class Solution:
    """Solved ratings: the league mean, each team's offense and defense, home edge."""

    mean: float
    offense: dict[int, float]
    defense: dict[int, float]
    iterations: int
    home: float = 0.0


def solve(
    observations: Sequence[Observation],
    *,
    ridge: float = RIDGE_GAMES,
    home_field: bool = False,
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
    home = 0.0
    placed = [o for o in observations if o.side] if home_field else []
    for _ in range(max_iterations):
        iterations += 1
        change = 0.0
        for team in teams:
            rows = made.get(team, ())
            new = sum(
                o.value - mean - home * o.side - defense[o.opponent] for o in rows
            ) / (len(rows) + ridge)
            change = max(change, abs(new - offense[team]))
            offense[team] = new
        for team in teams:
            rows = faced.get(team, ())
            new = sum(
                o.value - mean - home * o.side - offense[o.team] for o in rows
            ) / (len(rows) + ridge)
            change = max(change, abs(new - defense[team]))
            defense[team] = new
        if placed:
            new = sum(
                o.side * (o.value - mean - offense[o.team] - defense[o.opponent])
                for o in placed
            ) / len(placed)
            change = max(change, abs(new - home))
            home = new
        if change < tolerance:
            break
    else:
        logger.warning(
            "Opponent-adjusted solve did not converge in %d passes", iterations
        )
    return Solution(mean, offense, defense, iterations, home)


def observations_for(
    metric: Metric, season_id: int, before: datetime | None
) -> list[Observation]:
    """Return every team-game of ``metric`` in the counted games before ``before``.

    The keys are team-season ids. A box-score metric needs the rows of both
    sides; a game missing either side's row (or with no plays, for a per-play
    rate) is skipped.
    """
    games = counted_games().filter(season_id=season_id)
    if before is not None:
        # ``lt`` also drops games with no kickoff time, which cannot be placed.
        games = games.filter(start_date__lt=before)
    rows = list(
        games.values_list(
            "pk",
            "home_team_season_id",
            "away_team_season_id",
            "home_points",
            "away_points",
            "neutral_site",
        )
    )
    values: defaultdict[tuple[int, int], dict[str, float]] = defaultdict(dict)
    if metric.box_key is not None:
        for game_id, team_season_id, key, value in TeamGameStat.objects.filter(
            game__in=games, stat_definition__key__in=metric.inputs
        ).values_list("game_id", "team_season_id", "stat_definition__key", "value"):
            values[game_id, team_season_id][key] = value
    observed: list[Observation] = []
    for game_id, home, away, home_points, away_points, neutral in rows:
        if metric.box_key is None:
            mine = float(home_points or 0)
            theirs = float(away_points or 0)
        else:
            found = [_value(metric, values.get((game_id, t), {})) for t in (home, away)]
            if found[0] is None or found[1] is None:
                continue
            mine, theirs = found[0], found[1]
        side = 0 if neutral else 1
        observed.append(Observation(home, away, mine, side))
        observed.append(Observation(away, home, theirs, -side))
    return observed


def _value(metric: Metric, stats: Mapping[str, float]) -> float | None:
    """Return one team's number for ``metric`` in a game, or None if unknown."""
    if metric.box_key is None or metric.box_key not in stats:
        return None
    if metric.per_key is None:
        return stats[metric.box_key]
    plays = stats.get(metric.per_key)
    if plays is None or plays == 0:
        return None
    return stats[metric.box_key] / plays


def adjusted_team_stats(
    season_id: int,
    keys: Sequence[str] | None = None,
    *,
    before: datetime | None = None,
    options: AdjustOptions = DEFAULT_OPTIONS,
) -> dict[int, dict[str, float]]:
    """Return ``{team season id: {stat key: value}}`` for the adjusted ``keys``.

    ``keys`` defaults to every adjusted stat. Each metric is solved once, however
    many of its keys are wanted. ``before`` counts only games that kicked off
    strictly before it, for the fitted home edge as much as for the ratings.
    """
    wanted = set(ADJUSTED_KEYS if keys is None else keys) & ADJUSTED_KEYS
    result: defaultdict[int, dict[str, float]] = defaultdict(dict)
    for metric in METRICS:
        if not {metric.for_key, metric.against_key} & wanted:
            continue
        solution = solve(
            observations_for(metric, season_id, before),
            ridge=options.ridge,
            home_field=options.home_field,
        )
        if solution is None:
            continue
        for team, rating in solution.offense.items():
            if metric.for_key in wanted:
                result[team][metric.for_key] = solution.mean + rating
        for team, rating in solution.defense.items():
            if metric.against_key in wanted:
                result[team][metric.against_key] = solution.mean + rating
    return dict(result)


def required_inputs(key: str) -> tuple[str, ...]:
    """Return the box-score keys behind one adjusted ``key`` (none for points)."""
    return _BY_KEY[key].inputs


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
