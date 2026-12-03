"""Access rule and sample data for the staff-only UI kit page.

The UI kit shows every layout partial with made-up data, so the base layout
can be checked at each screen width before real pages exist.
"""

from dataclasses import dataclass

from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.auth.models import AnonymousUser
from django.core.paginator import Page, Paginator
from django.http import QueryDict

from core.forms.ui_kit_filters import UiKitFilterForm
from core.services.navigation import NavEntry, NavItem, build_nav
from core.services.tables import Column, Table, build_table

PAGE_SIZE = 10

# Invented schools, so the page never shows real data.
_SAMPLE_TEAMS: tuple[tuple[str, str], ...] = tuple(
    (f"{place} {mascot}", conference)
    for place, conference in (
        ("Ashford", "east"),
        ("Bramble", "west"),
        ("Cedar Falls", "east"),
        ("Dunmore", "west"),
        ("Elk Ridge", "east"),
        ("Fairhaven", "west"),
        ("Glenwood", "east"),
        ("Harrow", "west"),
    )
    for mascot in ("Owls", "Comets", "Foxes")
)

# Real pages for the sample menu, so the header nav and drawer have links even
# before any section page has landed.
SAMPLE_NAV: tuple[NavEntry, ...] = (
    NavEntry(label="UI kit", url_name="core:ui-kit"),
    NavEntry(label="Admin", url_name="admin:index"),
)

COLUMNS: tuple[Column, ...] = (
    Column(label="Rank", numeric=True, frozen=True),
    Column(label="Team", frozen=True),
    Column(label="Points per game", numeric=True),
    Column(label="Yards per play", numeric=True),
    Column(label="Points allowed", numeric=True),
    Column(label="Turnover margin", numeric=True),
    Column(label="Conference", secondary=True),
    Column(label="Third-down rate", numeric=True, secondary=True),
)


@dataclass(frozen=True, slots=True, kw_only=True)
class UiKitSamples:
    """The sample objects the UI kit template renders."""

    filter_form: UiKitFilterForm
    table: Table
    page: Page
    empty_table: Table
    nav: list[NavItem]


def can_view_ui_kit(user: AbstractBaseUser | AnonymousUser) -> bool:
    """Return whether ``user`` may open the UI kit: active staff only."""
    # is_staff lives on AbstractUser, not AbstractBaseUser, so read it safely.
    return bool(
        user.is_authenticated and user.is_active and getattr(user, "is_staff", False)
    )


def _sample_rows() -> list[tuple[object, ...]]:
    """Return a deterministic row for every invented team."""
    return [
        (
            rank,
            name,
            f"{45 - rank * 0.7:.1f}",
            f"{7.4 - rank * 0.06:.2f}",
            f"{14 + rank * 0.9:.1f}",
            f"{12 - rank}",
            conference.title(),
            f"{52 - rank * 0.8:.1f}%",
        )
        for rank, (name, conference) in enumerate(_SAMPLE_TEAMS, start=1)
    ]


def build_samples(query: QueryDict, path: str) -> UiKitSamples:
    """Build the samples, filtering and paginating rows by the query string.

    ``path`` is the current request path, used to mark the current nav link.
    """
    form = UiKitFilterForm(query, label_suffix="")
    rows = _sample_rows()
    if form.is_valid():
        search = str(form.cleaned_data["q"]).strip().lower()
        conference = str(form.cleaned_data["conference"])
        rows = [
            row
            for row in rows
            if search in str(row[1]).lower()
            and (not conference or str(row[6]).lower() == conference)
        ]
    page = Paginator(rows, PAGE_SIZE).get_page(query.get("page"))
    table = build_table(
        caption="Sample team stats",
        columns=COLUMNS,
        rows=page.object_list,
        empty_title="No teams match",
        empty_message="Try a different search or conference.",
        table_id="sample-teams",
    )
    empty_table = build_table(
        caption="Sample table with no rows",
        columns=COLUMNS,
        rows=[],
        empty_title="No games yet",
        empty_message="Stats appear here after the first sync.",
        table_id="sample-empty",
    )
    return UiKitSamples(
        filter_form=form,
        table=table,
        page=page,
        empty_table=empty_table,
        nav=build_nav(path, SAMPLE_NAV),
    )
