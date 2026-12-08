"""Turn a leaderboard URL into an export of every ranked row (E11-05).

The query string is the page's (``category``, ``stat``, ``dir``, ``season``,
``conference``, ``division``, ``position``, ``minimum``, ``show_all``), so a
"download" link keeps whatever the page is showing. Unlike the page, an export
has no ``page``: it walks the whole ranked cohort in pages of ``MAX_PAGE_SIZE``
and yields rows as it goes. Values are raw numbers, not the page's formatted
text, and every stat of the category is included.
"""

import logging
from collections.abc import Iterator, Mapping
from dataclasses import replace
from itertools import count

from core.services.export_stream import Cell, ExportTable
from stats.forms.team_leaderboard_filters import ALL
from stats.models import StatDefinition
from stats.services import player_leaderboard_page as players
from stats.services import team_leaderboard_page as teams
from stats.services.leaderboard import (
    MAX_PAGE_SIZE,
    EntityName,
    LeaderboardFilters,
    LeaderboardQuery,
    LeaderboardRow,
    run_leaderboard,
)
from stats.services.leaderboard_tabs import PLAYER_TABS, TABS, get_player_tab, get_tab
from stats.services.qualifiers import resolve_qualifier

logger = logging.getLogger(__name__)

type Params = Mapping[str, str]


def _rows(
    query: LeaderboardQuery, stat_keys: tuple[str, ...]
) -> Iterator[tuple[Cell, ...]]:
    """Yield one row per ranked entity, one page of the query at a time."""
    for number in count(1):
        page = run_leaderboard(replace(query, page=number))
        for row in page.rows:
            yield _row(query.entity, row, stat_keys)
        if not page.rows or number * query.page_size >= page.total:
            return


def _row(
    entity: EntityName, row: LeaderboardRow, stat_keys: tuple[str, ...]
) -> tuple[Cell, ...]:
    """Return the cells of one ranked row, matching ``_columns``."""
    values = tuple(row.values.get(key) for key in stat_keys)
    if entity == "team":
        return (
            row.rank,
            row.name,
            row.conference,
            row.percentile,
            row.qualified,
            *values,
        )
    return (
        row.rank,
        row.name,
        row.team,
        row.conference,
        row.position,
        row.percentile,
        row.qualified,
        *values,
    )


def _columns(entity: EntityName, stat_keys: tuple[str, ...]) -> tuple[str, ...]:
    """Return the column names: identity, rank facts, then one per stat key."""
    if entity == "team":
        head: tuple[str, ...] = (
            "rank",
            "team",
            "conference",
            "percentile",
            "qualified",
        )
    else:
        head = (
            "rank",
            "player",
            "team",
            "conference",
            "position",
            "percentile",
            "qualified",
        )
    return (*head, *stat_keys)


def _filters_and_definitions(
    entity: EntityName, params: Params
) -> tuple[int, str, dict[str, StatDefinition], LeaderboardFilters, list[str]] | None:
    """Resolve ``params`` to season, sort stat, stats, filters and tab keys.

    Returns None when there is no data to rank. Unknown values fall back to
    defaults exactly as the page does.
    """
    if entity == "team":
        seasons = teams._seasons()
        season = teams.choose_season(params.get("season"), seasons)
        position = ""
        tab = get_tab(params.get("category"))
        definitions = teams._definitions(tab)
    else:
        seasons = players._seasons()
        season = teams.choose_season(params.get("season"), seasons)
        positions = players._positions(season) if season is not None else []
        position = params.get("position", players.ALL_POSITIONS)
        if position not in positions:
            position = players.ALL_POSITIONS
        tab = get_player_tab(params.get("category"), position)
        definitions = players._definitions(tab)
    sort_key = params.get("stat") or ""
    if sort_key not in definitions:
        sort_key = next((k for k in tab.stat_keys if k in definitions), "")
    if season is None or not sort_key:
        return None
    division = params.get("division")
    if division not in {value for value, _ in teams.DIVISIONS}:
        division = teams.DEFAULT_DIVISION
    conferences = teams.conferences_for(season, division)
    conference = next(
        (c for c in conferences if c.pk == teams.parse_int(params.get("conference"))),
        None,
    )
    filters = LeaderboardFilters(
        conference_id=conference.pk if conference else None,
        classification=None if division == ALL else division,
        position=position or None,
    )
    available = [k for k in tab.stat_keys if k in definitions]
    return season, sort_key, definitions, filters, available


def leaderboard_export(entity: EntityName, params: Params) -> ExportTable:
    """Return the export of the leaderboard that ``params`` describes.

    The table is lazy: pages are fetched as the response is written. With no
    data the export is just the header row.
    """
    tabs = TABS if entity == "team" else PLAYER_TABS
    resolved = _filters_and_definitions(entity, params)
    if resolved is None:
        logger.debug("Leaderboard export has no data (%d categories)", len(tabs))
        return ExportTable(
            entity=f"{entity}-leaderboard",
            season=None,
            columns=_columns(entity, ()),
            rows=(),
        )
    season, sort_key, definitions, filters, stat_keys = resolved
    minimum = teams.parse_int(params.get("minimum"))
    if minimum is not None and minimum < 0:
        minimum = None
    qualifier = resolve_qualifier(definitions[sort_key], season, minimum)
    query = LeaderboardQuery(
        entity=entity,
        season=season,
        sort_key=sort_key,
        stat_keys=tuple(stat_keys),
        filters=filters,
        qualifier=qualifier.qualifier if qualifier else None,
        include_unqualified=params.get("show_all") in {"on", "1", "true"},
        direction=teams.parse_direction(params.get("dir")),
        page=1,
        page_size=MAX_PAGE_SIZE,
    )
    keys = tuple(stat_keys)
    return ExportTable(
        entity=f"{entity}-leaderboard-{sort_key.split('.')[-1]}",
        season=season,
        columns=_columns(entity, keys),
        rows=_rows(query, keys),
    )
