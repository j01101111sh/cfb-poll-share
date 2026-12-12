"""Tests for the team leaderboard page service: tabs, params and table layout."""

import json
from pathlib import Path
from typing import Any, cast

import pytest
from django.utils.html import strip_tags

from stats.models import Classification, Conference, StatDefinition, Team
from stats.services.derived_sql import is_rankable
from stats.services.leaderboard_tabs import TABS, get_tab
from stats.services.stat_format import format_stat_value
from stats.services.team_leaderboard_page import PAGE_SIZE, build_team_leaderboard
from stats.tests.factories import (
    ConferenceFactory,
    SeasonFactory,
    StatDefinitionFactory,
    TeamFactory,
    TeamSeasonFactory,
    TeamSeasonStatFactory,
)


def _text(cell: object) -> str:
    """Return a table cell's visible text, dropping any link markup."""
    return strip_tags(str(cell))


SEED = Path(__file__).parents[1] / "data" / "stat_definitions.json"
YEAR = 2025


def _seed_stat(key: str, *, higher: bool = True, decimals: int = 0) -> StatDefinition:
    """Create a stored team stat with ``key``."""
    return StatDefinitionFactory.create(
        key=key,
        label=f"Label {key}",
        short_label=key[-6:],
        higher_is_better=higher,
        source_field=key,
        decimals=decimals,
    )


def test_every_tab_stat_exists_and_can_be_ranked_or_is_stored() -> None:
    """Each listed key is a seeded team stat, and a derived one must be rankable."""
    seeded = {
        d["key"]: d
        for d in json.loads(SEED.read_text())["definitions"]
        if d["entity"] == "team"
    }
    for tab in TABS:
        assert len(tab.headline) >= 3
        assert len(set(tab.stat_keys)) == len(tab.stat_keys)
        for key in tab.stat_keys:
            assert key in seeded, key
            assert not seeded[key]["deprecated"], key
            if seeded[key]["is_derived"]:
                assert is_rankable(key), key


def test_unknown_tab_slug_falls_back_to_the_first_tab() -> None:
    """A hand-edited ``category`` never errors."""
    assert get_tab("nonsense") is TABS[0]
    assert get_tab(None) is TABS[0]


@pytest.mark.parametrize(
    ("unit", "decimals", "value", "expected"),
    [
        ("count", 0, 1234.0, "1,234"),
        ("yards", 1, 5.25, "5.2"),
        ("fraction", 1, 0.4567, "45.7%"),
        ("percent", 0, 40.0, "40%"),
        ("ppa", 3, 0.1234, "0.123"),
    ],
)
def test_format_stat_value(
    unit: str, decimals: int, value: float, expected: str
) -> None:
    """Units and decimals decide how a value reads."""
    definition = StatDefinition(unit=unit, decimals=decimals)
    assert format_stat_value(definition, value) == expected


def test_format_missing_value_is_a_dash() -> None:
    """A team without the stat shows an em dash."""
    assert format_stat_value(StatDefinition(unit="count"), None) == "—"


@pytest.mark.django_db
class TestBuild:
    """Page building against real rows."""

    def _board_data(self) -> tuple[str, str]:
        """Create three FBS teams and an FCS team with one tab stat, and return keys."""
        key = TABS[3].headline[0]  # team.off_ppa, a stored stat
        other = TABS[3].headline[1]
        stat = _seed_stat(key, decimals=3)
        _seed_stat(other, higher=False, decimals=3)
        season = SeasonFactory.create(year=YEAR)
        sec = ConferenceFactory.create(name="SEC")
        big = ConferenceFactory.create(name="Big Ten")
        for school, conference, value, division in [
            ("Alpha", sec, 0.30, Classification.FBS),
            ("Bravo", big, 0.20, Classification.FBS),
            ("Charlie", sec, 0.10, Classification.FBS),
            ("Delta", None, 0.50, Classification.FCS),
        ]:
            ts = TeamSeasonFactory.create(
                season=season,
                team=TeamFactory.create(school=school),
                conference=conference,
                classification=division,
            )
            TeamSeasonStatFactory.create(
                team_season=ts, stat_definition=stat, value=value
            )
        return key, other

    def test_defaults_to_the_first_tab(self) -> None:
        """No params: the offense tab; with none of its stats defined there is no table."""
        self._board_data()
        board = build_team_leaderboard({})
        assert board.tabs[0].current
        assert board.table is None

    def test_efficiency_tab_ranks_and_filters(self) -> None:
        """Sort, division and conference narrow the same cohort the service ranks."""
        self._board_data()
        board = build_team_leaderboard({"category": "efficiency"})
        assert board.table is not None
        names = [_text(row[1].value) for row in board.table.rows]
        assert names == ["Alpha", "Bravo", "Charlie"]
        assert [row[0].value for row in board.table.rows] == [1, 2, 3]

        everyone = build_team_leaderboard({"category": "efficiency", "division": "all"})
        assert everyone.total == 4

        sec_id = Conference.objects.get(name="SEC").pk
        sec = build_team_leaderboard(
            {"category": "efficiency", "conference": str(sec_id)}
        )
        assert sec.table is not None
        assert [_text(row[1].value) for row in sec.table.rows] == ["Alpha", "Charlie"]

    def test_sort_headers_toggle_and_mark_aria_sort(self) -> None:
        """The sort column links to the reverse direction; others link to best first."""
        _key, other = self._board_data()
        board = build_team_leaderboard({"category": "efficiency"})
        assert board.table is not None
        sorted_col = next(c for c in board.table.columns if c.sort_direction)
        assert sorted_col.sort_direction == "descending"
        assert sorted_col.sort_href is not None
        assert "dir=asc" in sorted_col.sort_href
        ascending = build_team_leaderboard({"category": "efficiency", "dir": "asc"})
        assert ascending.table is not None
        assert [_text(r[1].value) for r in ascending.table.rows] == [
            "Charlie",
            "Bravo",
            "Alpha",
        ]
        others = [
            c
            for c in board.table.columns
            if c.sort_href is not None and c.sort_direction is None
        ]
        assert all("dir=" not in (c.sort_href or "") for c in others)
        assert any(f"stat={other}" in (c.sort_href or "") for c in others)

    def test_bad_params_fall_back_to_defaults(self) -> None:
        """Junk season, conference, page, stat, division and dir never raise."""
        self._board_data()
        board = build_team_leaderboard(
            {
                "category": "efficiency",
                "season": "abc",
                "conference": "x",
                "page": "-3",
                "stat": "team.nope",
                "division": "zzz",
                "dir": "sideways",
            }
        )
        assert board.table is not None
        assert board.total == 3

    def test_page_past_the_end_shows_the_last_page(self) -> None:
        """A stale ``page`` steps back instead of showing an empty table."""
        self._board_data()
        board = build_team_leaderboard({"category": "efficiency", "page": "99"})
        assert board.table is not None
        assert len(board.table.rows) == 3
        assert board.page_obj is not None
        assert board.page_obj.number == 1

    def test_tab_links_keep_filters_but_reset_sort_and_page(self) -> None:
        """Switching tabs keeps season and division, drops stat, dir and page."""
        self._board_data()
        board = build_team_leaderboard(
            {
                "category": "efficiency",
                "division": "all",
                "stat": "team.def_ppa",
                "dir": "asc",
                "page": "2",
            }
        )
        href = board.tabs[1].href
        assert "category=defense" in href
        assert "division=all" in href
        assert "stat=" not in href
        assert "dir=" not in href
        assert "page=" not in href

    def test_no_data_gives_no_table(self) -> None:
        """With no stats at all the page has an empty state, not an error."""
        board = build_team_leaderboard({})
        assert board.table is None
        assert board.page_obj is None
        assert board.total == 0

    def test_paginates(self) -> None:
        """More than a page of teams gives a second page of the remaining rows."""
        key = TABS[3].headline[0]
        stat = _seed_stat(key)
        season = SeasonFactory.create(year=YEAR)
        for index in range(PAGE_SIZE + 2):
            ts = TeamSeasonFactory.create(
                season=season, team=TeamFactory.create(school=f"T{index:03d}")
            )
            TeamSeasonStatFactory.create(
                team_season=ts, stat_definition=stat, value=index
            )
        second = build_team_leaderboard({"category": "efficiency", "page": "2"})
        assert second.table is not None
        assert len(second.table.rows) == 2
        assert second.page_obj is not None
        assert second.page_obj.has_previous()

    def test_drawer_holds_conference_and_percentile(self) -> None:
        """Rank, team and up to three stats are primary; the rest is secondary."""
        self._board_data()
        board = build_team_leaderboard({"category": "efficiency"})
        assert board.table is not None
        secondary = [c.label for c in board.table.columns if c.secondary]
        assert secondary[:2] == ["Conference", "Percentile"]
        assert len(board.table.primary_columns) == 2 + 2  # only 2 stats are defined


@pytest.mark.django_db
def test_seasons_without_stats_are_not_offered() -> None:
    """Only seasons with at least one team stat row appear, newest first."""
    stat = _seed_stat("team.off_ppa")
    for year, with_stat in [(2023, True), (2024, False), (2025, True)]:
        ts = TeamSeasonFactory.create(
            season=SeasonFactory.create(year=year), team=TeamFactory.create()
        )
        if with_stat:
            TeamSeasonStatFactory.create(team_season=ts, stat_definition=stat, value=1)
    board = build_team_leaderboard({"category": "efficiency"})
    choices = [value for value, _ in cast(Any, board.form.fields["season"]).choices]
    assert choices == ["2025", "2023"]


@pytest.mark.django_db
def test_team_names_link_to_the_team_profile() -> None:
    """Each team name on the board links to its profile page."""
    TestBuild()._board_data()
    board = build_team_leaderboard({"category": "efficiency"})
    assert board.table is not None
    cell = str(board.table.rows[0][1].value)
    team = Team.objects.get(school="Alpha")
    assert f'href="/teams/{team.pk}/"' in cell
    assert _text(cell) == "Alpha"


def test_name_cell_is_plain_text_without_a_url() -> None:
    """With no profile route the name is returned unlinked."""
    from stats.services.profile_links import name_cell

    assert name_cell("Plain U", None) == "Plain U"


def test_name_cell_link_is_not_boosted() -> None:
    """A profile link opts out of the board's htmx boost (regression for #526).

    Boosted, the click asks the profile for a partial and the board swaps in
    the profile's trend fragment instead of navigating to the page.
    """
    from stats.services.profile_links import name_cell

    assert 'hx-boost="false"' in str(name_cell("Alpha", "/teams/1/"))
