"""Read the stored computer ratings: which snapshot to use and how teams rank.

Ratings are comparison baselines, never inputs to a ranking. Two questions are
answered here. For the comparison view: which snapshot was current at a poll
week (``release_at_week``). For picks: which snapshot was known before a lock
(``release_before``), which only counts a snapshot whose ``available_from`` is
strictly earlier, so nothing seen after kickoff can reach a pick.

Page requests never call CFBD; everything here reads the local warehouse.
"""

from dataclasses import dataclass
from datetime import datetime

from stats.models import RatingSystem, SeasonType, TeamRating

# Regular-season weeks come before postseason ones.
_TYPE_ORDER = {SeasonType.REGULAR: 0, SeasonType.POSTSEASON: 1}

# Systems in the order the page shows them.
SYSTEM_ORDER: tuple[str, ...] = (
    RatingSystem.SP,
    RatingSystem.FPI,
    RatingSystem.SRS,
    RatingSystem.ELO,
)


@dataclass(frozen=True, slots=True)
class RatingEntry:
    """One team's rating in a snapshot, ranked by value (1 is best)."""

    team_season_id: int
    value: float
    rank: int


@dataclass(frozen=True, slots=True)
class RatingSnapshot:
    """A system's ratings for one week, and the week they are labelled with."""

    system: str
    season_type: str
    week: int
    entries: dict[int, RatingEntry]


def _position(season_type: str, week: int) -> tuple[int, int]:
    """Return a sortable position for a release week."""
    return (_TYPE_ORDER.get(SeasonType(season_type), 2), week)


def rank_by_value(values: dict[int, float]) -> dict[int, RatingEntry]:
    """Rank ``{team season id: value}`` high to low; ties share a rank.

    Ranking is by value because only some systems publish a rank. Ties give
    ``1, 2, 2, 4``.
    """
    ordered = sorted(values.items(), key=lambda item: (-item[1], item[0]))
    entries: dict[int, RatingEntry] = {}
    previous: float | None = None
    rank = 0
    for index, (team_season_id, value) in enumerate(ordered, start=1):
        if value != previous:
            rank, previous = index, value
        entries[team_season_id] = RatingEntry(team_season_id, value, rank)
    return entries


def _latest(
    season: int,
    system: str,
    *,
    before: datetime | None = None,
    upto: tuple[str, int] | None = None,
) -> RatingSnapshot | None:
    """Return the latest snapshot matching the limits, or None."""
    rows = TeamRating.objects.filter(season_id=season, system=system)
    if before is not None:
        rows = rows.filter(available_from__lt=before)
    releases = set(rows.values_list("season_type", "week").distinct())
    if upto is not None:
        limit = _position(*upto)
        releases = {r for r in releases if _position(*r) <= limit}
    if not releases:
        return None
    season_type, week = max(releases, key=lambda r: _position(*r))
    values = {
        row.team_season_id: row.value
        for row in rows.filter(season_type=season_type, week=week)
    }
    return RatingSnapshot(system, season_type, week, rank_by_value(values))


def release_at_week(
    season: int, system: str, season_type: str, week: int
) -> RatingSnapshot | None:
    """Return the system's latest snapshot labelled no later than the given week."""
    return _latest(season, system, upto=(season_type, week))


def release_before(season: int, system: str, moment: datetime) -> RatingSnapshot | None:
    """Return the system's latest snapshot first stored strictly before ``moment``.

    Use the pick's lock time as ``moment``: a rating stored at or after it is
    ignored.
    """
    return _latest(season, system, before=moment)
