"""How closely an unsaved recipe's order agrees with the latest polls (#598).

The builder's preview ranks every team on season-to-date stats; the newest poll
release of that season is the closest poll to compare. Agreement is the rank
correlation over the teams both place and the overlap of the two top 25s. It
reads only the local warehouse, so a page request never calls CFBD.
"""

import logging
from dataclasses import dataclass

from rankings.services.compare import rank_correlation
from rankings.services.ranking_results import POLL_ORDER, PollWeek, poll_weeks
from rankings.services.scoring import ScoringResult
from stats.models import PollEntry, PollType

logger = logging.getLogger(__name__)

TOP_N = 25


@dataclass(frozen=True, slots=True)
class PollAgreement:
    """Agreement with one poll's release.

    ``spearman`` is None when fewer than two teams are in both. ``top_overlap``
    counts the poll's top 25 that are also in the recipe's top 25.
    """

    poll: str
    week_label: str
    overlap: int
    spearman: float | None
    top_overlap: int
    top_size: int


def poll_ranks(season: int, week: PollWeek) -> dict[str, dict[int, int]]:
    """Return ``{poll type: {team id: rank}}`` for one poll release week."""
    entries = PollEntry.objects.filter(
        poll__season_id=season,
        poll__season_type=week.season_type,
        poll__week=week.week,
    ).values_list("poll__poll_type", "team_season__team_id", "rank")
    by_poll: dict[str, dict[int, int]] = {}
    for poll_type, team_id, rank in entries:
        by_poll.setdefault(poll_type, {})[team_id] = rank
    return by_poll


def poll_agreement(result: ScoringResult, season: int) -> tuple[PollAgreement, ...]:
    """Return agreement with each poll released in the season's latest poll week."""
    weeks = poll_weeks(season)
    if not weeks:
        return ()
    week = weeks[-1]
    own = {score.team_id: score.rank for score in result.scores}
    own_top = {team for team, rank in own.items() if rank <= TOP_N}
    by_poll = poll_ranks(season, week)
    rows: list[PollAgreement] = []
    for poll_type in POLL_ORDER:
        ranks = by_poll.get(poll_type)
        if ranks is None:
            continue
        correlation = rank_correlation(own, ranks)
        poll_top = {team for team, rank in ranks.items() if rank <= TOP_N}
        rows.append(
            PollAgreement(
                poll=str(PollType(poll_type).label),
                week_label=week.label,
                overlap=correlation.overlap,
                spearman=correlation.spearman,
                top_overlap=len(poll_top & own_top),
                top_size=len(poll_top),
            )
        )
    return tuple(rows)
