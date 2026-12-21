"""Turn a team leaderboard URL into everything the page renders.

All page state lives in the query string (``category``, ``stat``, ``dir``,
``season``, ``conference``, ``division``, ``q``, ``page``), so any view is a shareable
URL. Unknown or stale values fall back to defaults and never raise, because a
person can edit a URL by hand.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass, replace
from urllib.parse import urlencode

from django import forms
from django.core.paginator import Page, Paginator
from django.db.models import Exists, OuterRef
from django.urls import reverse

from core.services import features
from core.services.tables import Column, SortDirection, Table, build_table
from stats.forms.team_leaderboard_filters import (
    MAX_TEAM_QUERY_LENGTH,
    TeamLeaderboardFilterForm,
)
from stats.models import (
    Season,
    StatDefinition,
    StatEntity,
    TeamSeasonStat,
)
from stats.services.column_picker import (
    PARAM as COLUMNS_PARAM,
)
from stats.services.column_picker import (
    ColumnPicker,
    build_picker,
    resolve_row_columns,
)
from stats.services.column_preferences import Viewer, save_panel, saved_columns
from stats.services.filter_scope import (
    FilterScope,
    resolve_scope,
)
from stats.services.leaderboard import (
    LeaderboardFilters,
    LeaderboardPage,
    LeaderboardQuery,
)
from stats.services.leaderboard_cache import cached_leaderboard
from stats.services.leaderboard_tabs import TABS, LeaderboardTab, get_tab
from stats.services.loaded_seasons import has_multiple_seasons
from stats.services.profile_links import name_cell, team_season_urls
from stats.services.qualifiers import (
    ResolvedQualifier,
    resolve_qualifier,
    sample_stat_key,
    scaled_minimum,
    season_progress,
)
from stats.services.season import current_season
from stats.services.stat_format import MISSING, format_stat_value

logger = logging.getLogger(__name__)

PAGE_SIZE = 25
TABLE_ID = "team-leaderboard"

type Params = Mapping[str, str]


@dataclass(frozen=True, slots=True, kw_only=True)
class TabLink:
    """A category tab as a link that keeps the other filters."""

    label: str
    href: str
    current: bool
    # True for a link to a full page, which must not be swapped into the board.
    plain: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class TeamLeaderboardView:
    """Everything the template needs; ``table`` is None when there is no data."""

    tabs: tuple[TabLink, ...]
    form: TeamLeaderboardFilterForm
    table: Table | None
    page_obj: Page | None
    sort_label: str
    total: int
    reset_href: str
    qualifier_note: str = ""
    title: str = "Team leaderboards"
    noun: str = "team"
    empty_title: str = "No team stats yet"
    entity_links: tuple[TabLink, ...] = ()
    column_picker: ColumnPicker | None = None


def _entity_links() -> tuple[TabLink, ...]:
    """Return the links between the team and player boards; teams are current."""
    links = [TabLink(label="Teams", href=reverse("stats:leaderboards"), current=True)]
    if features.is_enabled("player_stats"):
        links.append(
            TabLink(
                label="Players",
                href=reverse("stats:player-leaderboards"),
                current=False,
            )
        )
    links.append(
        TabLink(
            label="Conferences",
            href=reverse("stats:conferences"),
            current=False,
            plain=True,
        )
    )
    return tuple(links)


def parse_int(value: str | None) -> int | None:
    """Parse ``value`` as an int, or None when it is missing or not a number."""
    try:
        return int(value) if value is not None and value != "" else None
    except ValueError:
        return None


def build_href(params: Params, **changes: str | None) -> str:
    """Return a query-only link: ``params`` with ``changes`` applied.

    A change of None removes the parameter. Page is dropped unless it is
    changed explicitly, since any other change starts again at page one.
    """
    merged = {k: v for k, v in params.items() if v and k != "page"}
    for key, value in changes.items():
        if value is None:
            merged.pop(key, None)
        else:
            merged[key] = value
    return "?" + urlencode(merged) if merged else "?"


def _seasons() -> list[int]:
    """Return the seasons that have any team data, newest first.

    ``Exists`` stops at the first stat row of each season, so the cost does not
    grow with the number of stat rows.
    """
    has_stats = TeamSeasonStat.objects.filter(team_season__season_id=OuterRef("year"))
    return list(
        Season.objects.filter(Exists(has_stats))
        .order_by("-year")
        .values_list("year", flat=True)
    )


def choose_season(raw: str | None, seasons: list[int]) -> int | None:
    """Pick the requested season, else the current one, else the newest."""
    requested = parse_int(raw)
    if requested in seasons:
        return requested
    current = current_season()
    return current if current in seasons else (seasons[0] if seasons else None)


def _definitions(tab: LeaderboardTab) -> dict[str, StatDefinition]:
    """Return the tab's stat definitions by key; missing ones are skipped."""
    found = StatDefinition.objects.filter(
        key__in=tab.stat_keys, entity=StatEntity.TEAM, deprecated=False
    )
    return {d.key: d for d in found}


def parse_team_query(raw: str | None) -> str:
    """Return the team search text: trimmed, whitespace collapsed and capped."""
    return " ".join((raw or "").split())[:MAX_TEAM_QUERY_LENGTH]


def parse_direction(raw: str | None) -> SortDirection | None:
    """Map ``?dir=asc|desc`` to a sort direction."""
    if raw == "asc":
        return "ascending"
    if raw == "desc":
        return "descending"
    return None


def _column_order(tab: LeaderboardTab, sort_key: str, known: set[str]) -> list[str]:
    """Return the tab's stat keys with the sort stat first."""
    keys = [k for k in tab.stat_keys if k in known]
    return [sort_key, *(k for k in keys if k != sort_key)]


def sort_href(params: Params, key: str, page: LeaderboardPage) -> str:
    """Return the link that sorts by ``key``, toggling when it is the sort stat."""
    if key != page.sort_stat.key:
        return build_href(params, stat=key, dir=None)
    flipped = "asc" if page.direction == "descending" else "desc"
    return build_href(params, stat=key, dir=flipped)


def _build_table(
    params: Params,
    tab: LeaderboardTab,
    definitions: dict[str, StatDefinition],
    page: LeaderboardPage,
    primary: list[str],
) -> Table:
    """Lay the ranked rows out as the mobile data table.

    ``primary`` are the stats shown in each row; the tab's others go in the drawer.
    """
    order = _column_order(tab, page.sort_stat.key, set(definitions))
    drawer = [k for k in order if k not in primary]
    columns = [
        Column(label="Rank", numeric=True, frozen=True),
        Column(label="Team", frozen=True),
        *(
            Column(
                label=definitions[key].short_label,
                numeric=True,
                sort_href=sort_href(params, key, page),
                sort_direction=page.direction if key == page.sort_stat.key else None,
            )
            for key in primary
        ),
        Column(label="Conference", secondary=True),
        Column(label="Percentile", numeric=True, secondary=True),
        *(
            Column(label=definitions[key].label, numeric=True, secondary=True)
            for key in drawer
        ),
    ]
    urls = team_season_urls([row.entity_id for row in page.rows])
    rows = [
        [
            MISSING if row.rank is None else row.rank,
            name_cell(row.name, urls.get(row.entity_id)),
            *(format_stat_value(definitions[k], row.values.get(k)) for k in primary),
            row.conference or MISSING,
            MISSING if row.percentile is None else f"{row.percentile:g}",
            *(format_stat_value(definitions[k], row.values.get(k)) for k in drawer),
        ]
        for row in page.rows
    ]
    return build_table(
        caption=f"Team {page.sort_stat.label} leaders",
        columns=columns,
        rows=rows,
        empty_title="No teams match these filters",
        empty_message="Try another search, season, conference or division.",
        table_id=TABLE_ID,
    )


def scaled_default(definition: StatDefinition, season: int) -> int | None:
    """Return the stat's default minimum scaled to the games played so far."""
    default = definition.default_qualifier_minimum
    if default is None:
        return None
    return scaled_minimum(default, season_progress(season))


def set_choices(
    form: TeamLeaderboardFilterForm, name: str, choices: list[tuple[str, str]]
) -> None:
    """Set the choices of the form's ChoiceField ``name``."""
    field = form.fields[name]
    if not isinstance(field, forms.ChoiceField):
        raise TypeError(f"{name} is not a ChoiceField")
    field.choices = choices


def _build_form(
    *,
    tab: LeaderboardTab,
    definitions: dict[str, StatDefinition],
    seasons: list[int],
    scope: FilterScope,
    season: int | None,
    sort_key: str,
    sort_stat: StatDefinition | None,
    minimum: int | None,
    show_all: bool,
    team_query: str,
) -> TeamLeaderboardFilterForm:
    """Return the filter bar form with its choices and current values."""
    form = TeamLeaderboardFilterForm(
        initial={
            "category": tab.slug,
            "q": team_query,
            "season": str(season) if season is not None else "",
            "conference": scope.conference_value,
            "division": scope.division,
            "stat": sort_key,
            "minimum": minimum,
            "show_all": show_all,
        }
    )
    form.fields["q"].widget.attrs.update(
        {
            "hx-get": reverse("stats:leaderboards"),
            "hx-trigger": "input changed delay:250ms, search",
            "hx-include": "closest form",
            "hx-sync": "this:replace",
        }
    )
    set_choices(form, "season", [(str(y), str(y)) for y in seasons])
    if not has_multiple_seasons():
        # One season leaves nothing to choose; the page uses it by default.
        del form.fields["season"]
    set_choices(form, "conference", scope.conference_choices())
    set_choices(form, "division", list(scope.divisions))
    set_choices(
        form,
        "stat",
        [(k, definitions[k].label) for k in tab.stat_keys if k in definitions],
    )
    if sort_stat is None or season is None or sample_stat_key(sort_stat) is None:
        # A stat with no sample basis has no minimum to set.
        del form.fields["minimum"], form.fields["show_all"]
    else:
        field = form.fields["minimum"]
        field.label = f"Minimum {sort_stat.sample_basis.replace('_', ' ')}"
        scaled = scaled_default(sort_stat, season)
        if scaled is not None:
            field.widget.attrs["placeholder"] = str(scaled)
    return form


def build_team_leaderboard(params: Params, user: Viewer = None) -> TeamLeaderboardView:
    """Resolve ``params`` (a request's query string) into the page's content."""
    tab = get_tab(params.get("category"))
    definitions = _definitions(tab)
    seasons = _seasons()
    season = choose_season(params.get("season"), seasons)
    scope = resolve_scope(season, params.get("division"), params.get("conference"))
    sort_key = params.get("stat") or ""
    if sort_key not in definitions:
        # Fall back to the tab's first headline stat that is defined.
        sort_key = next((k for k in tab.stat_keys if k in definitions), "")
    minimum = parse_int(params.get("minimum"))
    if minimum is not None and minimum < 0:
        minimum = None
    show_all = params.get("show_all") in {"on", "1", "true"}
    team_query = parse_team_query(params.get("q"))
    qualifier = (
        resolve_qualifier(definitions[sort_key], season, minimum)
        if season is not None and sort_key
        else None
    )
    form = _build_form(
        tab=tab,
        definitions=definitions,
        seasons=seasons,
        scope=scope,
        season=season,
        sort_key=sort_key,
        sort_stat=definitions.get(sort_key),
        minimum=minimum,
        show_all=show_all,
        team_query=team_query,
    )
    tabs = tuple(
        TabLink(
            label=t.label,
            href=build_href(params, category=t.slug, stat=None, dir=None, cols=None),
            current=t.slug == tab.slug,
        )
        for t in TABS
    )
    reset = build_href({}, category=tab.slug)
    entity_links = _entity_links()
    if season is None or not sort_key:
        return TeamLeaderboardView(
            tabs=tabs,
            form=form,
            table=None,
            page_obj=None,
            sort_label="",
            total=0,
            reset_href=reset,
            entity_links=entity_links,
        )

    filters = replace(scope.leaderboard_filters(), team_query=team_query)
    page = _run(params, definitions, season, sort_key, filters, qualifier, show_all)
    available = [k for k in tab.stat_keys if k in definitions]
    saved = saved_columns(user, "team", tab.slug)
    columns = resolve_row_columns(params.get(COLUMNS_PARAM), saved, available, sort_key)
    shown = columns.shown
    # Only a URL choice goes back through the filter bar; a saved default stays saved.
    form.initial[COLUMNS_PARAM] = ",".join(shown) if columns.from_url else ""
    table = _build_table(params, tab, definitions, page, shown)
    paginator = Paginator(range(page.total), PAGE_SIZE)
    return TeamLeaderboardView(
        tabs=tabs,
        form=form,
        table=table,
        page_obj=paginator.get_page(page.page) if page.total else None,
        sort_label=page.sort_stat.label,
        total=page.total,
        reset_href=reset,
        qualifier_note=" ".join(
            part
            for part in (
                describe_qualifier(qualifier, show_all),
                "Ranks are among the teams that match your search."
                if team_query
                else "",
            )
            if part
        ),
        entity_links=entity_links,
        column_picker=build_picker(
            params,
            definitions,
            available,
            shown,
            customised=columns.customised,
            reset_href=build_href(params, cols=None),
            order_href=lambda cols: build_href(params, cols=cols),
            save=save_panel(user, "team", tab.slug, columns, params, saved is not None),
        ),
    )


def describe_qualifier(
    qualifier: ResolvedQualifier | None, show_all: bool, noun: str = "team"
) -> str:
    """Describe the minimum sample in force, or return an empty string."""
    if qualifier is None:
        return ""
    basis = qualifier.basis.replace("_", " ")
    if show_all:
        return f"{noun.capitalize()}s below {qualifier.minimum} {basis} are listed last and unranked."
    return f"Only {noun}s with at least {qualifier.minimum} {basis} are ranked."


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
        entity="team",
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
