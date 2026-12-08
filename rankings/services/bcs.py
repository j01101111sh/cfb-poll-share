"""A BCS-style composite of two polls and computer ratings, for a past week.

This rebuilds the shape of the old Bowl Championship Series formula; it is not
the official standings. A team's score is the plain average of up to three
components, each a share between 0 and 1:

- the AP poll share,
- the Coaches poll share,
- the computer share.

A poll share is the rank's poll points over the most a team can earn:
``(26 - rank) / 25``, so first is 1, 25th is 0.04 and unranked is 0. CFBD
stores ranks, not each poll's points, so rank points stand in for vote points.
The original used the Harris poll in place of AP; Harris is not on CFBD.

The computer share is the same rank-points share for each stored rating system
(SP+, FPI, SRS, Elo), averaged. When a team is rated by four or more systems
the best and worst are dropped first, as the BCS did. The original computers
(Anderson and Hester, Massey, Sagarin and others) are not on CFBD, so this is an
approximation and is labelled as one.

A component is used only if its data exists for the chosen week (a poll
released, a rating snapshot labelled at or before it). Components that are not
available are left out of the average and named in ``notes``.

Everything reads stored data as of the chosen week, so nothing released later
reaches the result. Ratings are the exception to be honest about: CFBD gives only
the latest ratings, so a snapshot labelled with a past week was first stored
later (see ``docs/ratings-sync.md``). Page requests never call CFBD.
"""

import logging
from dataclasses import dataclass, replace

from stats.models import (
    Poll,
    PollEntry,
    PollType,
    RatingSystem,
    TeamSeason,
)
from stats.services.ratings import SYSTEM_ORDER, release_at_week

logger = logging.getLogger(__name__)

# Rank points follow the polls' 25-place ladder.
LADDER = 25

# The BCS dropped each team's best and worst computer when it had enough of them.
TRIM_FROM = 4

# Scores are compared to this many places so float noise is never a tie-breaker.
_PLACES = 9


@dataclass(frozen=True, slots=True)
class BcsRow:
    """One team of the BCS-style order.

    The shares are None when that component is unavailable or, for a poll, the
    team is unranked (an unranked team scores 0, shown as ``NR`` by ``poll_rank``).
    """

    rank: int
    team_season_id: int
    team: str
    score: float
    ap_share: float | None
    coaches_share: float | None
    computer_share: float | None
    ap_rank: int | None
    coaches_rank: int | None
    computer_ranks: dict[str, int]


@dataclass(frozen=True, slots=True)
class BcsResult:
    """The BCS-style order for one season and week, with what it was built from."""

    season: int
    season_type: str
    week: int
    rows: tuple[BcsRow, ...]
    components: tuple[str, ...]
    notes: tuple[str, ...]


def share(rank: int | None) -> float:
    """Return a rank's share of the best possible poll points (0 when unranked)."""
    if rank is None or rank > LADDER:
        return 0.0
    return (LADDER + 1 - rank) / LADDER


def computer_share(ranks: list[int | None]) -> float:
    """Return the computer share for one team from each system's rank.

    ``None`` is a system that did not rate the team and counts as 0. With four
    or more systems the highest and lowest shares are dropped before averaging.
    """
    shares = sorted(share(rank) for rank in ranks)
    if len(shares) >= TRIM_FROM:
        shares = shares[1:-1]
    return sum(shares) / len(shares)


def _poll_ranks(
    season: int, season_type: str, week: int, poll_type: str
) -> dict[int, int] | None:
    """Return ``{team season id: rank}`` for a poll that week, or None if unreleased."""
    polls = Poll.objects.filter(
        season_id=season, season_type=season_type, week=week, poll_type=poll_type
    )
    if not polls.exists():
        return None
    entries = PollEntry.objects.filter(poll__in=polls)
    return {e.team_season_id: e.rank for e in entries}


def build_bcs(season: int, season_type: str, week: int) -> BcsResult:
    """Return the top 25 BCS-style order for the week.

    Only teams ranked by a poll or in the top 25 of a rating system can score,
    since everyone else would score 0 in every component.
    """
    notes: list[str] = []
    components: list[str] = []
    ap = _poll_ranks(season, season_type, week, PollType.AP)
    coaches = _poll_ranks(season, season_type, week, PollType.COACHES)
    for label, ranks in (("AP Top 25", ap), ("Coaches Poll", coaches)):
        if ranks is None:
            notes.append(f"{label} has no release this week, so it is left out.")
        else:
            components.append(label)
    systems: dict[str, dict[int, int]] = {}
    for system in SYSTEM_ORDER:
        snapshot = release_at_week(season, system, season_type, week)
        if snapshot is not None and snapshot.entries:
            systems[system] = {t: e.rank for t, e in snapshot.entries.items()}
    if systems:
        names = ", ".join(str(RatingSystem(s).label) for s in systems)
        components.append(f"Computer ({names})")
    else:
        notes.append(
            "No computer ratings are stored for this week, so they are left out."
        )
    if not components:
        return BcsResult(season, season_type, week, (), (), tuple(notes))

    candidates: set[int] = set()
    for ranks in (ap, coaches, *systems.values()):
        if ranks is not None:
            candidates |= {t for t, r in ranks.items() if r <= LADDER}
    scored: list[tuple[float, int, str, int, BcsRow]] = []
    names_by_id = {
        ts.pk: ts.team.school
        for ts in TeamSeason.objects.filter(
            season_id=season, pk__in=candidates
        ).select_related("team")
    }
    for team_id in candidates & names_by_id.keys():
        ap_rank = ap.get(team_id) if ap is not None else None
        coaches_rank = coaches.get(team_id) if coaches is not None else None
        ratings = {s: r[team_id] for s, r in systems.items() if team_id in r}
        ap_share = share(ap_rank) if ap is not None else None
        coaches_share = share(coaches_rank) if coaches is not None else None
        computer = (
            computer_share([systems[s].get(team_id) for s in systems])
            if systems
            else None
        )
        parts = [v for v in (ap_share, coaches_share, computer) if v is not None]
        score = sum(parts) / len(parts)
        best_poll = min(
            (r for r in (ap_rank, coaches_rank) if r is not None), default=99
        )
        row = BcsRow(
            rank=0,
            team_season_id=team_id,
            team=names_by_id[team_id],
            score=score,
            ap_share=ap_share,
            coaches_share=coaches_share,
            computer_share=computer,
            ap_rank=ap_rank,
            coaches_rank=coaches_rank,
            computer_ranks=ratings,
        )
        scored.append((-round(score, _PLACES), best_poll, row.team, team_id, row))
    scored.sort(key=lambda item: item[:4])
    rows = tuple(
        replace(item[4], rank=place)
        for place, item in enumerate(scored[:LADDER], start=1)
    )
    logger.debug(
        "Built BCS-style order: %d teams, %d components", len(rows), len(components)
    )
    return BcsResult(season, season_type, week, rows, tuple(components), tuple(notes))
