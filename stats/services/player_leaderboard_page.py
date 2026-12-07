"""Turn a player leaderboard URL into everything the page renders.

State lives in the query string like the team board (``category``, ``stat``,
``dir``, ``season``, ``position``, ``conference``, ``division``, ``minimum``,
``show_all``, ``page``); bad values fall back to defaults. When the URL names
no ``category``, the chosen ``position`` picks the starting tab, so a
quarterback lands on passing stats.
"""

import logging
from dataclasses import replace

from django import forms
from django.core.paginator import Paginator
from django.db.models import Exists, OuterRef
from django.urls import reverse
from django.utils.html import format_html
from django.utils.safestring import SafeString

from core.services.tables import Column, Table, build_table
from stats.forms.player_leaderboard_filters import PlayerLeaderboardFilterForm
from stats.forms.team_leaderboard_filters import ALL
from stats.models import (
    Conference,
    PlayerSeason,
    PlayerSeasonStat,
    Season,
    StatDefinition,
    StatEntity,
)
from stats.services.column_picker import PARAM as COLUMNS_PARAM
from stats.services.column_picker import build_picker, resolve_row_columns
from stats.services.column_preferences import Viewer, save_panel, saved_columns
from stats.services.leaderboard import (
    LeaderboardFilters,
    LeaderboardPage,
    LeaderboardQuery,
)
from stats.services.leaderboard_cache import cached_leaderboard
from stats.services.leaderboard_tabs import PLAYER_TABS, LeaderboardTab, get_player_tab
from stats.services.profile_links import RowLinks, player_season_links
from stats.services.qualifiers import ResolvedQualifier, resolve_qualifier
from stats.services.qualifiers import sample_stat_key as sample_key
from stats.services.stat_format import MISSING, format_stat_value
from stats.services.team_leaderboard_page import (
    DEFAULT_DIVISION,
    DIVISIONS,
    PAGE_SIZE,
    Params,
    TabLink,
    TeamLeaderboardView,
    build_href,
    choose_season,
    conferences_for,
    describe_qualifier,
    parse_direction,
    parse_int,
    scaled_default,
    set_choices,
    sort_href,
)

logger = logging.getLogger(__name__)

TABLE_ID = "player-leaderboard"
ALL_POSITIONS = ""


def _seasons() -> list[int]:
    """Return the seasons that have any player stats, newest first.

    ``Exists`` stops at the first stat row of each season (see the team page).
    """
    has_stats = PlayerSeasonStat.objects.filter(
        player_season__season_id=OuterRef("year")
    )
    return list(
        Season.objects.filter(Exists(has_stats))
        .order_by("-year")
        .values_list("year", flat=True)
    )


def _positions(season: int) -> list[str]:
    """Return the position codes with stats in ``season``, alphabetically."""
    return list(
        PlayerSeason.objects.filter(season_id=season, stats__isnull=False)
        .exclude(position="")
        .order_by(
            "position"
        )  # replaces the model's default order, which breaks distinct
        .values_list("position", flat=True)
        .distinct()
    )


def _definitions(tab: LeaderboardTab) -> dict[str, StatDefinition]:
    """Return the tab's player stat definitions by key; missing ones are skipped."""
    found = StatDefinition.objects.filter(
        key__in=tab.stat_keys, entity=StatEntity.PLAYER, deprecated=False
    )
    return {d.key: d for d in found}


def _name_cell(name: str, url: str | None) -> str | SafeString:
    """Return ``name``, as a link when the profile page exists."""
    return (
        format_html('<a href="{}" class="link">{}</a>', url, name)
        if url is not None
        else name
    )


def _build_table(
    params: Params,
    tab: LeaderboardTab,
    definitions: dict[str, StatDefinition],
    page: LeaderboardPage,
    links: dict[int, RowLinks],
    primary: list[str],
) -> Table:
    """Lay the ranked players out as the mobile data table.

    ``primary`` are the stats shown in each row; the tab's others go in the drawer.
    """
    known = [k for k in tab.stat_keys if k in definitions]
    order = [page.sort_stat.key, *(k for k in known if k != page.sort_stat.key)]
    drawer = [k for k in order if k not in primary]
    columns = [
        Column(label="Rank", numeric=True, frozen=True),
        Column(label="Player", frozen=True),
        Column(label="Team"),
        *(
            Column(
                label=definitions[key].short_label,
                numeric=True,
                sort_href=sort_href(params, key, page),
                sort_direction=page.direction if key == page.sort_stat.key else None,
            )
            for key in primary
        ),
        Column(label="Position", secondary=True),
        Column(label="Conference", secondary=True),
        Column(label="Percentile", numeric=True, secondary=True),
        *(
            Column(label=definitions[key].label, numeric=True, secondary=True)
            for key in drawer
        ),
    ]
    rows = []
    for row in page.rows:
        link = links.get(row.entity_id, RowLinks(player=None, team=None))
        rows.append(
            [
                MISSING if row.rank is None else row.rank,
                _name_cell(row.name, link.player),
                _name_cell(row.team, link.team),
                *(
                    format_stat_value(definitions[k], row.values.get(k))
                    for k in primary
                ),
                row.position or MISSING,
                row.conference or MISSING,
                MISSING if row.percentile is None else f"{row.percentile:g}",
                *(format_stat_value(definitions[k], row.values.get(k)) for k in drawer),
            ]
        )
    return build_table(
        caption=f"Player {page.sort_stat.label} leaders",
        columns=columns,
        rows=rows,
        empty_title="No players match these filters",
        empty_message="Try another season, position or conference, or lower the minimum.",
        table_id=TABLE_ID,
    )


def _build_form(
    *,
    tab: LeaderboardTab,
    params: Params,
    definitions: dict[str, StatDefinition],
    seasons: list[int],
    positions: list[str],
    conferences: list[Conference],
    season: int | None,
    position: str,
    conference: Conference | None,
    division: str,
    sort_key: str,
    minimum: int | None,
    show_all: bool,
) -> PlayerLeaderboardFilterForm:
    """Return the filter bar form with its choices and current values."""
    form = PlayerLeaderboardFilterForm(
        initial={
            # Empty keeps the position-driven default tab when the bar is applied.
            "category": params.get("category") or "",
            "season": str(season) if season is not None else "",
            "position": position,
            "conference": str(conference.pk) if conference else "",
            "division": division,
            "stat": sort_key,
            "minimum": minimum,
            "show_all": show_all,
        }
    )
    set_choices(form, "season", [(str(y), str(y)) for y in seasons])
    set_choices(
        form,
        "position",
        [(ALL_POSITIONS, "All positions"), *((p, p) for p in positions)],
    )
    set_choices(
        form,
        "conference",
        [("", "All conferences"), *((str(c.pk), c.name) for c in conferences)],
    )
    set_choices(form, "division", list(DIVISIONS))
    set_choices(
        form,
        "stat",
        [(k, definitions[k].label) for k in tab.stat_keys if k in definitions],
    )
    sort_stat = definitions.get(sort_key)
    if sort_stat is None or season is None or sample_key(sort_stat) is None:
        # A stat with no sample basis has no minimum to set.
        del form.fields["minimum"], form.fields["show_all"]
    else:
        field = form.fields["minimum"]
        if not isinstance(field, forms.IntegerField):
            raise TypeError("minimum is not an IntegerField")
        field.label = f"Minimum {sort_stat.sample_basis.replace('_', ' ')}"
        scaled = scaled_default(sort_stat, season)
        if scaled is not None:
            field.widget.attrs["placeholder"] = str(scaled)
    return form


def _entity_links() -> tuple[TabLink, ...]:
    """Return the links between the team and player boards; players are current."""
    return (
        TabLink(label="Teams", href=reverse("stats:leaderboards"), current=False),
        TabLink(
            label="Players", href=reverse("stats:player-leaderboards"), current=True
        ),
    )


def _run(
    params: Params,
    definitions: dict[str, StatDefinition],
    season: int,
    sort_key: str,
    filters: LeaderboardFilters,
    qualifier: ResolvedQualifier | None,
    show_all: bool,
) -> LeaderboardPage:
    """Run the leaderboard query, stepping back when the page is past the end."""
    query = LeaderboardQuery(
        entity="player",
        season=season,
        sort_key=sort_key,
        stat_keys=tuple(definitions),
        filters=filters,
        qualifier=qualifier.qualifier if qualifier else None,
        include_unqualified=show_all,
        direction=parse_direction(params.get("dir")),
        page=max(1, parse_int(params.get("page")) or 1),
        page_size=PAGE_SIZE,
    )
    result = cached_leaderboard(query)
    if not result.rows and query.page > 1 and result.total:
        logger.debug("Page %d is past the end; showing the last page", query.page)
        result = cached_leaderboard(replace(query, page=result.num_pages))
    return result


def build_player_leaderboard(
    params: Params, user: Viewer = None
) -> TeamLeaderboardView:
    """Resolve ``params`` (a request's query string) into the page's content."""
    seasons = _seasons()
    season = choose_season(params.get("season"), seasons)
    positions = _positions(season) if season is not None else []
    position = params.get("position", ALL_POSITIONS)
    if position not in positions:
        position = ALL_POSITIONS
    tab = get_player_tab(params.get("category"), position)
    definitions = _definitions(tab)
    division = params.get("division")
    if division not in {value for value, _ in DIVISIONS}:
        division = DEFAULT_DIVISION
    conferences = conferences_for(season, division) if season is not None else []
    conference = next(
        (c for c in conferences if c.pk == parse_int(params.get("conference"))), None
    )
    sort_key = params.get("stat") or ""
    if sort_key not in definitions:
        # Fall back to the tab's first headline stat that is defined.
        sort_key = next((k for k in tab.stat_keys if k in definitions), "")
    minimum = parse_int(params.get("minimum"))
    if minimum is not None and minimum < 0:
        minimum = None
    show_all = params.get("show_all") in {"on", "1", "true"}
    qualifier = (
        resolve_qualifier(definitions[sort_key], season, minimum)
        if season is not None and sort_key
        else None
    )
    form = _build_form(
        tab=tab,
        params=params,
        definitions=definitions,
        seasons=seasons,
        positions=positions,
        conferences=conferences,
        season=season,
        position=position,
        conference=conference,
        division=division,
        sort_key=sort_key,
        minimum=minimum,
        show_all=show_all,
    )
    # Tab links name the category, and keep the position so the filter survives.
    tabs = tuple(
        TabLink(
            label=t.label,
            href=build_href(params, category=t.slug, stat=None, dir=None, cols=None),
            current=t.slug == tab.slug,
        )
        for t in PLAYER_TABS
    )
    reset = build_href({}, category=params.get("category") or None)
    base = TeamLeaderboardView(
        tabs=tabs,
        form=form,
        table=None,
        page_obj=None,
        sort_label="",
        total=0,
        reset_href=reset,
        title="Player leaderboards",
        noun="player",
        empty_title="No player stats yet",
        entity_links=_entity_links(),
    )
    if season is None or not sort_key:
        return base

    filters = LeaderboardFilters(
        conference_id=conference.pk if conference else None,
        classification=None if division == ALL else division,
        position=position or None,
    )
    page = _run(params, definitions, season, sort_key, filters, qualifier, show_all)
    links = player_season_links([row.entity_id for row in page.rows])
    paginator = Paginator(range(page.total), PAGE_SIZE)
    available = [k for k in tab.stat_keys if k in definitions]
    saved = saved_columns(user, "player", tab.slug)
    columns = resolve_row_columns(params.get(COLUMNS_PARAM), saved, available, sort_key)
    shown = columns.shown
    # Only a URL choice goes back through the filter bar; a saved default stays saved.
    form.initial[COLUMNS_PARAM] = ",".join(shown) if columns.from_url else ""
    return replace(
        base,
        table=_build_table(params, tab, definitions, page, links, shown),
        column_picker=build_picker(
            params,
            definitions,
            available,
            shown,
            customised=columns.customised,
            reset_href=build_href(params, cols=None),
            columns_href=lambda cols: build_href(params, cols=cols),
            save=save_panel(
                user, "player", tab.slug, columns, params, saved is not None
            ),
        ),
        page_obj=paginator.get_page(page.page) if page.total else None,
        sort_label=page.sort_stat.label,
        total=page.total,
        qualifier_note=describe_qualifier(qualifier, show_all, "player"),
    )
