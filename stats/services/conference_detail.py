"""One conference's page: its strength for a season and its member teams.

The header numbers are the ones ``conference_strengths`` gives the
``/conferences/`` table, so the two pages cannot disagree. State lives in the
query string (``season``, ``sort``, ``dir``) and unknown values fall back to
defaults. Nothing here calls CFBD.
"""

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from django.http import Http404

from core.services.tables import Column, SortDirection, Table, build_table
from stats.models import Classification, Conference, Team, TeamSeason
from stats.services.conference_page import (
    format_margin,
    format_percent,
    format_record,
    strength_ranks,
)
from stats.services.conference_strength import (
    TeamStanding,
    conference_strengths,
    is_independent,
)
from stats.services.profile_links import name_cell
from stats.services.team_codes import team_paths
from stats.services.team_leaderboard_page import build_href
from stats.services.team_profile_page import parse_int

logger = logging.getLogger(__name__)

DEFAULT_SORT = "record"

type SortKey = tuple[float, float] | str

# A None key (a team with no games) sorts last in either direction.
_SORTS: dict[str, Callable[[TeamStanding], SortKey | None]] = {
    "team": lambda s: s.school.lower(),
    "record": lambda s: (
        None if s.record.win_pct is None else (s.record.win_pct, s.record.margin)
    ),
    "margin": lambda s: (
        None if s.record.average_margin is None else (s.record.average_margin, 0.0)
    ),
}
# Names read best A to Z; the numbers read best high to low.
_DEFAULT_DIRECTIONS: dict[str, SortDirection] = {
    "team": "ascending",
    "record": "descending",
    "margin": "descending",
}


@dataclass(frozen=True, slots=True, kw_only=True)
class ConferenceDetail:
    """What the conference page template needs."""

    name: str
    season: int
    teams: int
    rank: int | None
    strength: str
    # Strength as a fraction for the bar, None with no games to measure.
    strength_value: float | None
    record: str
    margin: str
    table: Table
    season_links: tuple[tuple[int, str], ...]


def _seasons(conference_id: int) -> list[int]:
    """Return the seasons with FBS teams in the conference, newest first."""
    return list(
        TeamSeason.objects.filter(
            conference_id=conference_id, classification=Classification.FBS
        )
        .order_by("-season_id")
        .values_list("season_id", flat=True)
        .distinct()
    )


def _sorted(
    members: Sequence[TeamStanding], sort: str, direction: SortDirection
) -> list[TeamStanding]:
    """Sort members by ``sort``, equal ones by school and valueless ones last."""
    value = _SORTS[sort]
    by_name = sorted(members, key=lambda s: s.school)
    have = [(key, s) for s in by_name if (key := value(s)) is not None]
    # A reversed sort is still stable, so ties stay in name order.
    have.sort(key=lambda pair: pair[0], reverse=direction == "descending")
    return [*(s for _, s in have), *(s for s in by_name if value(s) is None)]


def _table(
    name: str,
    season: int,
    members: Sequence[TeamStanding],
    params: Mapping[str, str],
) -> Table:
    """Lay the member teams out as a sortable table."""
    sort = params.get("sort", DEFAULT_SORT)
    if sort not in _SORTS:
        sort = DEFAULT_SORT
    direction = _DEFAULT_DIRECTIONS[sort]
    if params.get("dir") in ("asc", "desc"):
        direction = "ascending" if params["dir"] == "asc" else "descending"

    def head(label: str, key: str, *, numeric: bool = True) -> Column:
        """Return a sortable column that flips direction when current."""
        current = key == sort
        flipped = "asc" if direction == "descending" else "desc"
        return Column(
            label=label,
            numeric=numeric,
            sort_href=build_href(
                {"season": str(season)},
                sort=key,
                dir=flipped if current else None,
            ),
            sort_direction=direction if current else None,
        )

    teams = Team.objects.filter(pk__in=[s.team_id for s in members])
    paths = team_paths(teams)
    return build_table(
        caption=f"{name} teams, {season}",
        columns=[
            head("Team", "team", numeric=False),
            head("Record", "record"),
            head("Avg margin", "margin"),
        ],
        rows=[
            [
                name_cell(s.school, f"{paths[s.team_id]}?season={season}"),
                format_record(s.record),
                format_margin(s.record.average_margin),
            ]
            for s in _sorted(members, sort, direction)
        ],
        table_id="conference-teams",
    )


def build_conference_detail(pk: int, params: Mapping[str, str]) -> ConferenceDetail:
    """Build the page of conference ``pk`` from the query string ``params``.

    ``season`` defaults to the newest season the conference has FBS teams in.

    Raises:
        Http404: If there is no such conference, it is the independents'
            grouping, or it never had an FBS team season.
    """
    conference = Conference.objects.filter(pk=pk).first()
    if conference is None or is_independent(conference.name):
        raise Http404("No such conference")
    seasons = _seasons(conference.pk)
    if not seasons:
        raise Http404("No such conference")
    season = parse_int(params.get("season"))
    if season not in seasons:
        season = seasons[0]
    rows = conference_strengths(season)
    row = next(r for r in rows if r.conference_id == conference.pk)
    logger.debug("Built conference page %s for %s", conference.pk, season)
    return ConferenceDetail(
        name=conference.name,
        season=season,
        teams=row.teams,
        rank=strength_ranks(rows).get(conference.pk),
        strength=format_percent(row.strength),
        strength_value=row.strength,
        record=format_record(row.vs_fbs),
        margin=format_margin(row.margin),
        table=_table(conference.name, season, row.members, params),
        season_links=tuple((y, build_href({}, season=str(y))) for y in seasons),
    )
