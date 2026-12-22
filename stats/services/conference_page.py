"""The conference strength table: one row per FBS conference in a season.

State lives in the query string (``season``, ``sort``, ``dir``) so any view is
a shareable URL, and unknown values fall back to defaults. The measure is
defined in ``conference_strength``; this module only lays it out. Nothing here
calls CFBD.
"""

import logging
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

from django.db.models import Exists, OuterRef
from django.urls import reverse
from django.utils.http import urlencode

from core.services.tables import Column, SortDirection, Table, build_table
from stats.models import Season, TeamSeason
from stats.services.conference_strength import (
    ConferenceStrength,
    Record,
    TeamStanding,
    conference_strengths,
    is_independent,
)
from stats.services.profile_links import name_cell, team_season_urls
from stats.services.stat_format import MISSING
from stats.services.team_leaderboard_page import build_href, choose_season

logger = logging.getLogger(__name__)

TABLE_ID = "conference-strength"
DEFAULT_SORT = "strength"

type Params = Mapping[str, str]


@dataclass(frozen=True, slots=True, kw_only=True)
class ConferencePage:
    """What the template needs; ``table`` is None when no season has data."""

    season: int | None
    seasons: tuple[int, ...]
    table: Table | None
    season_links: tuple[tuple[int, str], ...]


# Each numeric sort's value; a missing value sorts last either way. The name
# sort is handled apart because its key is text.
_SORTS: dict[str, Callable[[ConferenceStrength], float | None]] = {
    "strength": lambda c: c.strength,
    "margin": lambda c: c.margin,
    "teams": lambda c: float(c.teams),
}
# Strength, margin and size read best high to low.
DEFAULT_DIRECTION: SortDirection = "descending"


def format_record(record: Record) -> str:
    """Return ``W-L`` (``W-L-T`` when there is a tie), or a dash with no games."""
    if not record.games:
        return MISSING
    base = f"{record.wins}-{record.losses}"
    return f"{base}-{record.ties}" if record.ties else base


def format_percent(value: float | None) -> str:
    """Return a fraction as a one-decimal percentage."""
    return MISSING if value is None else f"{value * 100:.1f}%"


def format_margin(value: float | None) -> str:
    """Return an average margin with an explicit sign."""
    return MISSING if value is None else f"{value:+.1f}"


def _seasons() -> list[int]:
    """Return the seasons with FBS team seasons, newest first."""
    has_teams = TeamSeason.objects.filter(
        season_id=OuterRef("year"), classification="fbs", conference__isnull=False
    )
    return list(
        Season.objects.filter(Exists(has_teams))
        .order_by("-year")
        .values_list("year", flat=True)
    )


def _sorted(
    rows: list[ConferenceStrength], sort: str, direction: SortDirection
) -> list[ConferenceStrength]:
    """Sort rows by ``sort``; rows with no value always come last."""
    value = _SORTS[sort]
    have = [r for r in rows if value(r) is not None]
    missing = sorted((r for r in rows if value(r) is None), key=lambda r: r.name)
    have.sort(
        key=lambda r: (value(r) or 0.0, r.name), reverse=direction == "descending"
    )
    return [*have, *missing]


def strength_ranks(rows: Iterable[ConferenceStrength]) -> dict[int, int]:
    """Return ``{conference id: rank}`` by strength, for those that have one."""
    ordered = sorted(
        (r for r in rows if r.strength is not None),
        key=lambda r: (-(r.strength or 0.0), r.name),
    )
    return {r.conference_id: i for i, r in enumerate(ordered, start=1)}


def _name_cell(row: ConferenceStrength, season: int) -> object:
    """Return the conference's name, linked to its page unless it has none."""
    if is_independent(row.name):
        return row.name
    url = reverse("stats:conference-page", kwargs={"pk": row.conference_id})
    return name_cell(row.name, f"{url}?{urlencode({'season': season})}")


def _team_cell(standing: TeamStanding | None, urls: Mapping[int, str]) -> object:
    """Return a team's link and record, or a dash."""
    if standing is None:
        return MISSING
    label = f"{standing.school} ({format_record(standing.record)})"
    return name_cell(label, urls.get(standing.team_season_id))


def build_conference_page(params: Params) -> ConferencePage:
    """Build the conference strength page for a query string."""
    seasons = _seasons()
    season = choose_season(params.get("season"), seasons)
    if season is None:
        return ConferencePage(season=None, seasons=(), table=None, season_links=())
    sort = params.get("sort", DEFAULT_SORT)
    if sort not in _SORTS:
        sort = DEFAULT_SORT
    direction: SortDirection = (
        "ascending" if params.get("dir") == "asc" else DEFAULT_DIRECTION
    )
    rows = _sorted(conference_strengths(season), sort, direction)
    # Rank is always by strength, so it stays put when another column sorts.
    ranks = strength_ranks(rows)
    kept = {k: v for k, v in params.items() if k == "season"}

    def head(label: str, key: str) -> Column:
        """Return a sortable numeric column that flips direction when current."""
        current = key == sort
        href = build_href(
            kept, sort=key, dir="asc" if current and direction == "descending" else None
        )
        return Column(
            label=label,
            numeric=True,
            sort_href=href,
            sort_direction=direction if current else None,
        )

    urls = team_season_urls(
        [
            s.team_season_id
            for row in rows
            for s in (row.top, row.bottom)
            if s is not None
        ]
    )
    table = build_table(
        caption=f"Conference strength, {season}",
        columns=[
            Column(label="Rank", numeric=True, frozen=True),
            Column(label="Conference", frozen=True),
            head("Strength", "strength"),
            Column(label="vs FBS", numeric=True),
            head("Margin", "margin"),
            head("Teams", "teams"),
            Column(label="vs FCS and lower", numeric=True, secondary=True),
            Column(label="Top team", secondary=True),
            Column(label="Bottom team", secondary=True),
        ],
        rows=[
            [
                ranks.get(row.conference_id, MISSING),
                _name_cell(row, season),
                format_percent(row.strength),
                format_record(row.vs_fbs),
                format_margin(row.margin),
                row.teams,
                format_record(row.vs_lower),
                _team_cell(row.top, urls),
                _team_cell(row.bottom, urls),
            ]
            for row in rows
        ],
        empty_title="No conferences yet",
        empty_message="Conferences appear once a season's teams are synced.",
        table_id=TABLE_ID,
    )
    logger.debug("Built conference strength table for %s (%s rows)", season, len(rows))
    return ConferencePage(
        season=season,
        seasons=tuple(seasons),
        table=table,
        season_links=tuple((y, build_href({}, season=str(y))) for y in seasons),
    )
