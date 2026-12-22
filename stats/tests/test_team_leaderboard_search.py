"""Tests for the team search on the team leaderboard (#834)."""

import pytest
from django.test import Client
from django.utils.html import strip_tags

from core.tests.support.layout import squash
from stats.forms.player_leaderboard_filters import PlayerLeaderboardFilterForm
from stats.models import Season, StatDefinition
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


def _ranks(params: dict[str, str]) -> dict[str, tuple[object, object]]:
    """Return each shown school's rank and percentile cells."""
    board = build_team_leaderboard({**BASE, **params})
    assert board.table is not None
    percentile = [c.label for c in board.table.columns].index("Percentile")
    return {
        strip_tags(str(row[1].value)): (row[0].value, row[percentile].value)
        for row in board.table.rows
    }


def _add_team(school: str, value: float) -> None:
    """Add one more ranked team to the season that ``_data`` created."""
    TeamSeasonStatFactory.create(
        team_season=TeamSeasonFactory.create(
            season=Season.objects.get(year=2025),
            team=TeamFactory.create(school=school),
        ),
        stat_definition=StatDefinition.objects.get(key="team.off_ppa"),
        value=value,
    )


def test_search_keeps_the_input_value_and_the_full_table_rank() -> None:
    """A matching team keeps its rank and percentile from the unfiltered table."""
    _data()
    everyone = _ranks({})
    board = build_team_leaderboard({**BASE, "q": "kansas"})
    assert board.form.initial["q"] == "kansas"
    assert board.total == 1
    assert _ranks({"q": "kansas"}) == {"Kansas": everyone["Kansas"]}
    assert everyone["Kansas"][0] == 3
    assert "match your search" not in board.qualifier_note


def test_search_keeps_a_shared_rank_shared() -> None:
    """A team tied with a hidden team still shows the rank they share."""
    _data()
    _add_team("Kentucky", 0.2)
    assert _ranks({"q": "kentucky"})["Kentucky"][0] == 2
    assert _ranks({"q": "north"})["Northwestern"][0] == 2
    assert _ranks({"q": "kansas"})["Kansas"][0] == 4


def test_search_ranks_the_same_in_either_direction() -> None:
    """Flipping the sort order changes neither a searched rank nor the total."""
    _data()
    assert _ranks({"q": "kansas", "dir": "asc"}) == _ranks({"q": "kansas"})


@pytest.mark.parametrize("show_all", [False, True])
def test_search_keeps_the_rank_with_a_minimum_sample(show_all: bool) -> None:
    """Teams below the minimum stay unranked and searching moves no rank."""
    stat = StatDefinitionFactory.create(
        key="team.off_ppa",
        source_field="ppa",
        short_label="Off PPA",
        sample_basis="plays",
        default_qualifier_minimum=10,
    )
    plays = StatDefinitionFactory.create(key="team.off_plays", source_field="plays")
    season = SeasonFactory.create(year=2025)
    for school, value, count in (
        ("Nebraska", 0.3, 50),
        ("Kansas", 0.1, 50),
        ("Rice", 0.2, 1),
    ):
        ts = TeamSeasonFactory.create(
            season=season, team=TeamFactory.create(school=school)
        )
        TeamSeasonStatFactory.create(team_season=ts, stat_definition=stat, value=value)
        TeamSeasonStatFactory.create(team_season=ts, stat_definition=plays, value=count)
    params = {"minimum": "10", **({"show_all": "on"} if show_all else {})}
    assert _ranks({**params, "q": "kansas"})["Kansas"][0] == 2
    rice = _ranks({**params, "q": "rice"})
    assert rice == ({"Rice": ("—", "—")} if show_all else {})
    assert build_team_leaderboard({**BASE, **params, "q": "rice"}).total == len(rice)


def test_search_total_and_rank_hold_past_the_last_page() -> None:
    """A searched page past the end counts matches and steps back to the last one."""
    _data()
    board = build_team_leaderboard({**BASE, "q": "kansas", "page": "5"})
    assert board.total == 1
    assert board.table is not None
    assert board.table.rows[0][0].value == 3


def test_search_keeps_the_rank_of_a_derived_stat() -> None:
    """A stat computed in SQL is ranked before the search too."""
    season = SeasonFactory.create(year=2025)
    StatDefinitionFactory.create(key="team.off_ppa", source_field="ppa")
    StatDefinitionFactory.create(
        key="team.net_ppa", is_derived=True, source_endpoint="", source_field=""
    )
    offense = StatDefinition.objects.get(key="team.off_ppa")
    defense = StatDefinitionFactory.create(key="team.def_ppa", source_field="d_ppa")
    for school, value in (("Nebraska", 0.3), ("Kansas", 0.1)):
        ts = TeamSeasonFactory.create(
            season=season, team=TeamFactory.create(school=school)
        )
        TeamSeasonStatFactory.create(
            team_season=ts, stat_definition=offense, value=value
        )
        TeamSeasonStatFactory.create(team_season=ts, stat_definition=defense, value=0.0)
    params = {"stat": "team.net_ppa", "q": "kansas"}
    assert _ranks(params)["Kansas"][0] == 2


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


def test_export_keeps_the_full_table_rank() -> None:
    """The download's rank matches the page's."""
    _data()
    rows = list(leaderboard_export("team", {**BASE, "q": "kansas"}).rows)
    assert [(r[0], r[1]) for r in rows] == [(3, "Kansas")]


def test_player_board_has_no_team_search() -> None:
    """The player form drops the team search field."""
    assert "q" not in PlayerLeaderboardFilterForm().fields
