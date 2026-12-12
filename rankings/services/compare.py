"""Compare two rankings: rank correlation, biggest gaps and a team's trajectory.

Each side is a ranking the viewer may open, read at one poll week (a hand-ordered
ranking has only its own week). The two sides may be the same ranking at two
weeks. Teams are matched on their season row, so both sides must be the same
season. Only teams ranked on both sides are compared; the page shows how many
that is. Nothing here calls CFBD or stores anything.

Correlations use only the overlap, re-ranked within it, so a team missing from
one side cannot distort the other teams' places. Spearman is
``1 - 6 * sum(d^2) / (n * (n^2 - 1))`` and Kendall is tau-a, ``(C - D) / (n(n-1)/2)``;
with no ties in a ranking the two agree with the usual definitions.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from django.core.exceptions import PermissionDenied, ValidationError

from accounts.models import User
from core.services.tables import Column, Table, build_table
from rankings.models import RankingConfig
from rankings.services.access import can_view
from rankings.services.compute import resolve_season
from rankings.services.ranking_results import (
    PollWeek,
    build_results,
    choose_week,
    poll_weeks,
)

logger = logging.getLogger(__name__)

# How many of the largest gaps the page lists.
GAP_LIMIT = 10


@dataclass(frozen=True, slots=True)
class Correlation:
    """Rank correlation over the teams both rankings place.

    ``spearman`` and ``kendall`` are None when fewer than two teams overlap.
    """

    overlap: int
    spearman: float | None
    kendall: float | None


@dataclass(frozen=True, slots=True)
class Gap:
    """One team's place in each ranking.

    ``difference`` is A's rank minus B's, so a positive number means B has the
    team higher (a smaller rank number).
    """

    team_season_id: int
    team: str
    rank_a: int
    rank_b: int

    @property
    def difference(self) -> int:
        """Return A's rank minus B's rank."""
        return self.rank_a - self.rank_b


@dataclass(frozen=True, slots=True)
class Side:
    """One ranking at one week, as the comparison reads it."""

    config: RankingConfig
    week: PollWeek | None
    label: str
    ranks: Mapping[int, int]
    names: Mapping[int, str]


@dataclass(frozen=True, slots=True)
class Comparison:
    """Everything the comparison page shows."""

    season: int
    a: Side
    b: Side
    correlation: Correlation
    gaps: tuple[Gap, ...]
    only_a: tuple[tuple[int, str], ...]
    only_b: tuple[tuple[int, str], ...]
    # Teams offered for the trajectory chart, and the one chosen.
    team_choices: tuple[tuple[int, str], ...]
    team_season_id: int | None
    # Chart payload (see frontend/src/chart.ts) and its table; None until asked for.
    chart: dict[str, Any] | None
    trajectory: Table | None


def _rerank(ranks: Mapping[int, int], keep: list[int]) -> dict[int, int]:
    """Return ``ranks`` restricted to ``keep`` and renumbered 1..n in the same order."""
    ordered = sorted(keep, key=lambda key: ranks[key])
    return {key: place for place, key in enumerate(ordered, start=1)}


def rank_correlation(a: Mapping[int, int], b: Mapping[int, int]) -> Correlation:
    """Return Spearman and Kendall correlation of two rankings over their overlap.

    ``a`` and ``b`` map a team to its rank. A rank may skip numbers; only the
    order matters.
    """
    shared = [key for key in a if key in b]
    n = len(shared)
    if n < 2:
        return Correlation(n, None, None)
    first = _rerank(a, shared)
    second = _rerank(b, shared)
    squares = sum((first[key] - second[key]) ** 2 for key in shared)
    spearman = 1 - 6 * squares / (n * (n * n - 1))
    concordant = discordant = 0
    for i, left in enumerate(shared):
        for right in shared[i + 1 :]:
            product = (first[left] - first[right]) * (second[left] - second[right])
            if product > 0:
                concordant += 1
            elif product < 0:
                discordant += 1
    kendall = (concordant - discordant) / (n * (n - 1) / 2)
    return Correlation(n, spearman, kendall)


def biggest_gaps(
    a: Mapping[int, int],
    b: Mapping[int, int],
    names: Mapping[int, str],
    limit: int = GAP_LIMIT,
) -> tuple[Gap, ...]:
    """Return the teams ranked on both sides whose places differ most.

    Ties on the size of the gap go to the better place in A, then the name.
    """
    gaps = [Gap(key, names.get(key, "?"), a[key], b[key]) for key in a if key in b]
    gaps.sort(key=lambda gap: (-abs(gap.difference), gap.rank_a, gap.team))
    return tuple(gaps[:limit])


def _week_for(config: RankingConfig, season: int, requested: str) -> PollWeek | None:
    """Return the week to read ``config`` at (None when the season has no polls)."""
    weeks = poll_weeks(season)
    if config.is_manual:
        # A hand-ordered ranking is for one week, whatever week was asked for.
        return next((w for w in weeks if w.key == config.week_key), None)
    return choose_week(weeks, requested)


def _side(user: User, config: RankingConfig, requested: str) -> Side:
    """Read ``config`` at ``requested`` week.

    Raises:
        PermissionDenied: If ``user`` may not open ``config``.
    """
    if not can_view(user, config):
        raise PermissionDenied
    season = resolve_season(config)
    week = _week_for(config, season, requested)
    results = build_results(config, week.key if week else "")
    ranks = {row.team_season_id: row.rank for row in results.rows}
    names = {row.team_season_id: row.team for row in results.rows}
    label = config.title if week is None else f"{config.title} ({week.label})"
    return Side(config, week, label, ranks, names)


def _trajectory(
    user: User, config: RankingConfig, season: int, team_season_id: int
) -> list[int | None]:
    """Return the team's rank in ``config`` at each of the season's poll weeks."""
    weeks = poll_weeks(season)
    if config.is_manual:
        # One fixed order: the same place at every week, so draw it only where it applies.
        side = _side(user, config, "")
        return [
            side.ranks.get(team_season_id)
            if side.week and w.key == side.week.key
            else None
            for w in weeks
        ]
    series: list[int | None] = []
    for week in weeks:
        results = build_results(config, week.key)
        series.append(
            next(
                (r.rank for r in results.rows if r.team_season_id == team_season_id),
                None,
            )
        )
    return series


def build_comparison(
    user: User,
    config_a: RankingConfig,
    config_b: RankingConfig,
    week_a: str = "",
    week_b: str = "",
    team_season_id: int | None = None,
    trajectory: bool = False,
) -> Comparison:
    """Compare ``config_a`` at ``week_a`` with ``config_b`` at ``week_b``.

    ``team_season_id`` picks the team drawn in the trajectory chart; the default
    is the team the two sides disagree on most. The chart builds each side once
    per poll week, which is slow, so it is only built when ``trajectory`` is True.

    Raises:
        PermissionDenied: If ``user`` may not open either ranking.
        ValidationError: If the rankings are for different seasons.
    """
    season = resolve_season(config_a)
    if resolve_season(config_b) != season:
        raise ValidationError("These rankings are for different seasons.")
    a = _side(user, config_a, week_a)
    b = _side(user, config_b, week_b)
    names = {**b.names, **a.names}
    gaps = biggest_gaps(a.ranks, b.ranks, names)
    only_a = tuple(
        sorted((r, names[k]) for k, r in a.ranks.items() if k not in b.ranks)
    )
    only_b = tuple(
        sorted((r, names[k]) for k, r in b.ranks.items() if k not in a.ranks)
    )
    choices = tuple(sorted(((k, names[k]) for k in names), key=lambda item: item[1]))
    chosen = team_season_id if team_season_id in names else None
    if chosen is None and gaps:
        chosen = gaps[0].team_season_id
    chart = table = None
    if chosen is not None and trajectory:
        chart, table = _chart(user, a, b, season, chosen, names[chosen])
    return Comparison(
        season=season,
        a=a,
        b=b,
        correlation=rank_correlation(a.ranks, b.ranks),
        gaps=gaps,
        only_a=only_a,
        only_b=only_b,
        team_choices=choices,
        team_season_id=chosen,
        chart=chart,
        trajectory=table,
    )


def _chart(
    user: User, a: Side, b: Side, season: int, team_season_id: int, team: str
) -> tuple[dict[str, Any], Table]:
    """Return the chart payload and its table for one team's rank across weeks."""
    weeks = poll_weeks(season)
    series_a = _trajectory(user, a.config, season, team_season_id)
    series_b = _trajectory(user, b.config, season, team_season_id)
    # Two lines of the same ranking would share a legend entry, so name the side.
    name_a, name_b = a.config.title, b.config.title
    if a.config.pk == b.config.pk:
        name_a, name_b = f"{name_a} (A)", f"{name_b} (B)"
    payload: dict[str, Any] = {
        "labels": [w.label for w in weeks],
        "series": [
            {"label": name_a, "data": series_a},
            {"label": name_b, "data": series_b},
        ],
        "reverse": True,
        "yTitle": "Rank",
    }
    rows = [
        (w.label, "—" if x is None else x, "—" if y is None else y)
        for w, x, y in zip(weeks, series_a, series_b, strict=True)
    ]
    table = build_table(
        caption=f"{team}: rank in each ranking by week",
        columns=[
            Column(label="Week", frozen=True),
            Column(label=name_a, numeric=True),
            Column(label=name_b, numeric=True),
        ],
        rows=rows,
        empty_title="No poll weeks stored",
        table_id="trajectory",
    )
    return payload, table


def gap_table(comparison: Comparison) -> Table:
    """Return the biggest gaps as a ``data_table`` table."""
    a, b = comparison.a.label, comparison.b.label
    rows = [
        (gap.team, gap.rank_a, gap.rank_b, _difference_text(gap.difference))
        for gap in comparison.gaps
    ]
    return build_table(
        caption="Teams the two rankings place furthest apart",
        columns=[
            Column(label="Team", frozen=True),
            Column(label=a, numeric=True),
            Column(label=b, numeric=True),
            Column(label="Gap", numeric=True),
        ],
        rows=rows,
        empty_title="No teams in common",
        empty_message="The two rankings share no ranked team.",
        table_id="gaps",
    )


def _difference_text(difference: int) -> str:
    """Return a gap as ``▲3`` (B higher), ``▼3`` (B lower) or ``=``."""
    if difference == 0:
        return "="
    return f"▲{difference}" if difference > 0 else f"▼{-difference}"
