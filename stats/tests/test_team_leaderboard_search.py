"""Tests for the team search on the team leaderboard (#834)."""

import pytest
from django.test import Client
from django.utils.html import strip_tags

from core.tests.support.layout import squash
from stats.forms.player_leaderboard_filters import PlayerLeaderboardFilterForm
from stats.services.leaderboard_export import leaderboard_export
from stats.services.team_leaderboard_page import (
    build_team_leaderboard,
    parse_team_query,
)
from stats.tests.factories import (
    SeasonFactory,
    StatDefinitionFactory,
    TeamFactory,
    TeamSeasonFactory,
    TeamSeasonStatFactory,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]

URL = "/leaderboards/"
PARTIAL = {"HX-Request-Type": "partial"}
BASE = {"category": "efficiency", "season": "2025", "division": "all"}


def _data() -> None:
    """Create three ranked teams with distinct names, mascots and abbreviations."""
    stat = StatDefinitionFactory.create(
        key="team.off_ppa", source_field="ppa", short_label="Off PPA", decimals=2
    )
    season = SeasonFactory.create(year=2025)
    teams = [
        ("Nebraska", "Cornhuskers", "NEB", 0.3),
        ("Northwestern", "Wildcats", "NU", 0.2),
        ("Kansas", "Jayhawks", "KU", 0.1),
    ]
    for school, mascot, abbreviation, value in teams:
        team = TeamFactory.create(
            school=school, mascot=mascot, abbreviation=abbreviation
        )
        ts = TeamSeasonFactory.create(season=season, team=team)
        TeamSeasonStatFactory.create(team_season=ts, stat_definition=stat, value=value)


def _names(params: dict[str, str]) -> list[str]:
    """Return the school names on the page, in order."""
    board = build_team_leaderboard({**BASE, **params})
    assert board.table is not None
    return [strip_tags(str(row[1].value)) for row in board.table.rows]


def test_parse_team_query_trims_collapses_and_caps() -> None:
    """Stray whitespace and very long text never reach the query."""
    assert parse_team_query("  New   Mexico ") == "New Mexico"
    assert parse_team_query(None) == ""
    assert len(parse_team_query("x" * 500)) == 100


@pytest.mark.parametrize(
    ("q", "expected"),
    [
        ("", ["Nebraska", "Northwestern", "Kansas"]),
        ("neb", ["Nebraska"]),
        ("NORTH", ["Northwestern"]),
        ("jayhawk", ["Kansas"]),
        ("ku", ["Kansas"]),
        ("nu", ["Northwestern"]),
        ("zzz", []),
    ],
)
def test_search_matches_school_mascot_and_abbreviation(
    q: str, expected: list[str]
) -> None:
    """The search is case-insensitive over school, mascot and abbreviation start."""
    _data()
    assert _names({"q": q}) == expected


def test_search_keeps_the_input_value_and_ranks_among_matches() -> None:
    """The box shows what was typed, and ranks count only the matching teams."""
    _data()
    board = build_team_leaderboard({**BASE, "q": "kansas"})
    assert board.form.initial["q"] == "kansas"
    assert board.table is not None
    assert board.table.rows[0][0].value == 1
    assert "match your search" in board.qualifier_note


def test_reset_link_and_tabs_handle_the_search() -> None:
    """Reset drops the search; tab links keep it."""
    _data()
    board = build_team_leaderboard({**BASE, "q": "kan"})
    assert "q=" not in board.reset_href
    assert all("q=kan" in tab.href for tab in board.tabs)


def test_search_input_is_wired_for_live_updates() -> None:
    """The input carries the htmx attributes and works as a plain form field."""
    _data()
    attrs = build_team_leaderboard(BASE).form.fields["q"].widget.attrs
    assert attrs["hx-get"] == URL
    assert "delay:250ms" in attrs["hx-trigger"]
    assert attrs["hx-include"] == "closest form"


def test_view_renders_search_box_and_filters_the_partial(client: Client) -> None:
    """A partial request returns only the matching rows, with the box intact."""
    _data()
    full = squash(client.get(URL, BASE).content.decode())
    assert 'name="q"' in full
    assert 'type="search"' in full
    response = client.get(URL, {**BASE, "q": "neb"}, headers=PARTIAL)
    html = squash(response.content.decode())
    assert "Nebraska" in html
    assert "Kansas" not in html
    assert 'value="neb"' in html
    assert 'id="id_q"' in html
    assert "HX-Request-Type" in response["Vary"]


def test_no_match_shows_the_empty_state(client: Client) -> None:
    """A search with no hits says so instead of showing an empty table."""
    _data()
    html = squash(client.get(URL, {**BASE, "q": "zzz"}).content.decode())
    assert "No teams match these filters" in html
    assert "Try another search" in html


def test_export_follows_the_search() -> None:
    """The download holds only the rows the page shows."""
    _data()
    table = leaderboard_export("team", {**BASE, "q": "neb"})
    rows = list(table.rows)
    assert [r[1] for r in rows] == ["Nebraska"]


def test_player_board_has_no_team_search() -> None:
    """The player form drops the team search field."""
    assert "q" not in PlayerLeaderboardFilterForm().fields
