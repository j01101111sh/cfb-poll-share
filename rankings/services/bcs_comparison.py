"""Set the BCS-style order beside one of our rankings and the season's final AP poll.

The comparison reads three things for one season and week: the BCS-style order
(``rankings.services.bcs``), optionally a ranking the member may open, and the
season's final AP poll as "what happened". Deltas are the other order's rank
minus the BCS-style rank, so a positive number means that order rates the team
higher (``▲3``). Nothing here calls CFBD or stores anything.
"""

import logging
from dataclasses import dataclass

from django.core.exceptions import PermissionDenied, ValidationError

from accounts.models import User
from core.services.tables import Column, Table, build_table
from rankings.models import RankingConfig
from rankings.services.access import can_view
from rankings.services.bcs import LADDER, BcsResult, build_bcs
from rankings.services.compute import resolve_season
from rankings.services.ranking_results import (
    PollWeek,
    build_results,
    poll_weeks,
)
from stats.models import Poll, PollEntry, PollType, TeamSeason

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ComparisonRow:
    """One team of the BCS-style top 25 beside the other orders.

    ``our_delta`` and ``final_delta`` are None when that order does not rank the
    team (or was not chosen).
    """

    bcs_rank: int
    team: str
    score: float
    our_rank: int | None
    our_delta: int | None
    final_rank: int | None
    final_delta: int | None
    ap_rank: int | None = None
    coaches_rank: int | None = None
    computer_share: float | None = None


@dataclass(frozen=True, slots=True)
class Comparison:
    """The comparison page's data."""

    bcs: BcsResult
    rows: tuple[ComparisonRow, ...]
    ranking: RankingConfig | None
    # Teams in our top 25 that the BCS-style top 25 left out: (rank, team).
    only_ours: tuple[tuple[int, str], ...]
    final_label: str


def final_ap(season: int) -> tuple[PollWeek, dict[int, int]] | None:
    """Return the season's last AP release and its ranks, or None if there is none."""
    for week in reversed(poll_weeks(season)):
        if PollType.AP in week.poll_types:
            polls = Poll.objects.filter(
                season_id=season,
                season_type=week.season_type,
                week=week.week,
                poll_type=PollType.AP,
            )
            entries = PollEntry.objects.filter(poll__in=polls)
            return week, {e.team_season_id: e.rank for e in entries}
    return None


def _our_ranks(
    user: User, ranking: RankingConfig, season: int, week: PollWeek
) -> dict[int, int]:
    """Return ``{team season id: rank}`` for ``ranking`` at ``week``.

    Raises:
        PermissionDenied: If ``user`` may not open ``ranking``.
        ValidationError: If it is for another season or, hand-ordered, another week.
    """
    if not can_view(user, ranking):
        raise PermissionDenied
    if resolve_season(ranking) != season:
        raise ValidationError("That ranking is for a different season.")
    if ranking.is_manual and ranking.week_key != week.key:
        raise ValidationError("That ranking is hand-ordered for a different week.")
    results = build_results(ranking, week.key)
    return {r.team_season_id: r.rank for r in results.rows}


def build_comparison(
    user: User, season: int, week: PollWeek, ranking: RankingConfig | None = None
) -> Comparison:
    """Compare the BCS-style order for ``week`` with ``ranking`` and the final AP poll."""
    bcs = build_bcs(season, week.season_type, week.week)
    ours = _our_ranks(user, ranking, season, week) if ranking else {}
    final = final_ap(season)
    final_ranks = final[1] if final else {}
    rows = []
    for row in bcs.rows:
        our_rank = ours.get(row.team_season_id)
        final_rank = final_ranks.get(row.team_season_id)
        rows.append(
            ComparisonRow(
                bcs_rank=row.rank,
                team=row.team,
                score=row.score,
                our_rank=our_rank,
                our_delta=None if our_rank is None else row.rank - our_rank,
                final_rank=final_rank,
                final_delta=None if final_rank is None else row.rank - final_rank,
                ap_rank=row.ap_rank,
                coaches_rank=row.coaches_rank,
                computer_share=row.computer_share,
            )
        )
    shown = {r.team_season_id for r in bcs.rows}
    names = {}
    if ours:
        names = {
            ts.pk: ts.team.school
            for ts in TeamSeason.objects.filter(pk__in=ours).select_related("team")
        }
    only_ours = tuple(
        sorted(
            (rank, names.get(pk, "?"))
            for pk, rank in ours.items()
            if rank <= LADDER and pk not in shown
        )
    )
    label = "Final AP" if not final else f"Final AP ({final[0].label})"
    return Comparison(bcs, tuple(rows), ranking, only_ours, label)


def delta_text(delta: int | None) -> str:
    """Return a delta as ``▲3``, ``▼2``, ``=`` or ``—`` when there is nothing to compare."""
    if delta is None:
        return "—"
    if delta == 0:
        return "="
    return f"▲{delta}" if delta > 0 else f"▼{-delta}"


def _rank_text(rank: int | None) -> str:
    """Return a poll rank, or ``NR`` for an unranked team."""
    return "NR" if rank is None else str(rank)


def comparison_table(comparison: Comparison) -> Table:
    """Return the comparison as a ``data_table`` table.

    Rank and team stay frozen. The component ranks go in the row drawer so the
    table fits 360 px.
    """
    final = comparison.final_label
    ours = comparison.ranking.title if comparison.ranking else "Our ranking"
    rows = [
        (
            row.bcs_rank,
            row.team,
            f"{row.score * 100:.1f}",
            "—" if row.our_rank is None else row.our_rank,
            delta_text(row.our_delta),
            _rank_text(row.final_rank),
            delta_text(row.final_delta),
            _rank_text(row.ap_rank),
            _rank_text(row.coaches_rank),
            "—" if row.computer_share is None else f"{row.computer_share * 100:.1f}",
        )
        for row in comparison.rows
    ]
    return build_table(
        caption="BCS-style top 25 compared with other orders",
        columns=[
            Column(label="BCS", numeric=True, frozen=True),
            Column(label="Team", frozen=True),
            Column(label="Score", numeric=True),
            Column(label=ours, numeric=True),
            Column(label=f"vs {ours}", numeric=True),
            Column(label=final, numeric=True),
            Column(label=f"vs {final}", numeric=True),
            Column(label="AP rank", numeric=True, secondary=True),
            Column(label="Coaches rank", numeric=True, secondary=True),
            Column(label="Computer share", numeric=True, secondary=True),
        ],
        rows=rows,
        empty_title="No BCS-style order for this week",
        empty_message="A poll or computer ratings must be stored for the week.",
        table_id="bcs",
    )
