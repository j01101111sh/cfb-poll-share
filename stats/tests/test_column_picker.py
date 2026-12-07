"""Tests for column choice: parsing, defaults, URL round trips and the page."""

import pytest
from django.http import QueryDict
from django.test import Client

from core.tests.support.layout import squash
from stats.models import StatDefinition, StatEntity
from stats.services.column_picker import (
    DEFAULT_COLUMNS,
    MAX_COLUMNS,
    build_picker,
    choose_columns,
    parse_columns,
)
from stats.services.leaderboard_tabs import TABS
from stats.services.team_leaderboard_page import build_team_leaderboard
from stats.tests.factories import (
    SeasonFactory,
    StatDefinitionFactory,
    TeamFactory,
    TeamSeasonFactory,
    TeamSeasonStatFactory,
)
from stats.views.query_params import flatten_query

AVAILABLE = ["a", "b", "c", "d", "e", "f", "g", "h"]


def test_parse_columns_drops_blanks_and_duplicates() -> None:
    """Whitespace, empty parts and repeats vanish; order is kept."""
    assert parse_columns(" b, a,,b ,c") == ["b", "a", "c"]
    assert parse_columns(None) == []
    assert parse_columns("") == []


def test_default_columns_are_the_sort_stat_and_the_next_stats() -> None:
    """Nothing chosen: the sort stat first, then the category's order."""
    assert choose_columns(None, AVAILABLE, "c") == (["c", "a", "b"], False)
    assert len(choose_columns("", AVAILABLE, "a")[0]) == DEFAULT_COLUMNS


def test_chosen_columns_keep_order_and_put_the_sort_stat_first() -> None:
    """The sort stat leads; the rest follow the order the URL gave."""
    cols, custom = choose_columns("e,d,a", AVAILABLE, "b")
    assert cols == ["b", "e", "d", "a"]
    assert custom


def test_unknown_columns_are_ignored_and_all_unknown_means_default() -> None:
    """Hand-edited keys never error; a list with no valid key is the default."""
    assert choose_columns("zzz,c", AVAILABLE, "a") == (["a", "c"], True)
    assert choose_columns("zzz", AVAILABLE, "a") == (["a", "b", "c"], False)


def test_column_count_is_capped() -> None:
    """More than the maximum are cut off after the first ones."""
    cols, _ = choose_columns(",".join(AVAILABLE), AVAILABLE, "a")
    assert len(cols) == MAX_COLUMNS
    assert cols[0] == "a"


def test_checkboxes_join_into_the_comma_list() -> None:
    """Repeated ``cols`` values flatten to the URL form; other keys keep the last."""
    query = QueryDict("cols=a&cols=b&season=2024&season=2025")
    assert flatten_query(query) == {"cols": "a,b", "season": "2025"}
    assert flatten_query(QueryDict("")) == {}


def test_every_category_default_has_its_sort_stat_and_two_more() -> None:
    """Each tab's default is a full set of DEFAULT_COLUMNS stats."""
    for tab in TABS:
        cols, custom = choose_columns(None, list(tab.stat_keys), tab.headline[0])
        assert cols == list(tab.headline[:DEFAULT_COLUMNS])
        assert not custom


@pytest.mark.django_db
class TestPage:
    """The picker on the team board."""

    def _data(self) -> None:
        """Create two teams with the four efficiency headline stats."""
        season = SeasonFactory.create(year=2025)
        stats = [
            StatDefinitionFactory.create(
                key=key,
                entity=StatEntity.TEAM,
                source_field=key,
                short_label=key[-5:],
                label=f"Label {key}",
            )
            for key in TABS[3].headline
        ]
        for i, school in enumerate(["Alpha", "Bravo"]):
            ts = TeamSeasonFactory.create(
                season=season, team=TeamFactory.create(school=school)
            )
            for stat in stats:
                TeamSeasonStatFactory.create(
                    team_season=ts, stat_definition=stat, value=10 - i
                )

    def test_default_shows_three_stats_and_no_custom_flag(self) -> None:
        """The default row has the first three stats; the fourth is in the drawer."""
        self._data()
        board = build_team_leaderboard({"category": "efficiency"})
        assert board.table is not None
        assert len(board.table.primary_columns) == 2 + 3
        assert board.column_picker is not None
        assert not board.column_picker.customised
        assert [c.checked for c in board.column_picker.choices] == [
            True,
            True,
            True,
            False,
        ]

    def test_chosen_columns_replace_the_row_stats(self) -> None:
        """Choosing the last stat shows it in the row and drops the third."""
        self._data()
        last = TABS[3].headline[3]
        board = build_team_leaderboard({"category": "efficiency", "cols": last})
        assert board.table is not None
        labels = [c.label for c in board.table.primary_columns]
        assert labels[2:] == [TABS[3].headline[0][-5:], last[-5:]]
        assert board.column_picker is not None
        assert board.column_picker.customised
        assert board.form.initial["cols"] == f"{TABS[3].headline[0]},{last}"

    def test_links_keep_columns_but_a_new_tab_drops_them(self) -> None:
        """Sort links keep ``cols``; tab links and the reset link do not."""
        self._data()
        last = TABS[3].headline[3]
        board = build_team_leaderboard({"category": "efficiency", "cols": last})
        assert board.table is not None
        sort_links = [
            c.sort_href for c in board.table.columns if c.sort_href is not None
        ]
        assert sort_links
        assert all("cols=" in link for link in sort_links)
        assert all("cols=" not in tab.href for tab in board.tabs)
        assert board.column_picker is not None
        assert "cols=" not in board.column_picker.reset_href
        assert ("category", "efficiency") in board.column_picker.hidden
        assert all(name != "cols" for name, _ in board.column_picker.hidden)

    @pytest.mark.usefixtures("recorded_manifest")
    def test_picker_form_round_trips_through_the_view(self, client: Client) -> None:
        """Checked boxes in the query string reach the table."""
        self._data()
        keys = TABS[3].headline
        response = client.get(
            "/leaderboards/",
            {"category": "efficiency", "cols": [keys[1], keys[3]]},
        )
        html = squash(response.content.decode())
        assert response.status_code == 200
        assert "Columns (custom)" in html
        assert f'value="{keys[3]}"' in html


def _defs(keys: list[str]) -> dict[str, StatDefinition]:
    """Return unsaved definitions labelled by key, enough for the picker."""
    return {k: StatDefinition(key=k, label=k.upper()) for k in keys}


def test_order_links_swap_neighbours_and_skip_the_sort_stat() -> None:
    """The sort stat has no controls; the ends lack the outward link."""
    picker = build_picker(
        {},
        _defs(AVAILABLE),
        AVAILABLE,
        ["a", "d", "c", "b"],
        customised=True,
        reset_href="?",
        order_href=lambda cols: f"?cols={cols}",
    )
    assert [i.key for i in picker.order] == ["d", "c", "b"]
    first, middle, last = picker.order
    assert first.left_href is None
    assert first.right_href == "?cols=c,d,b"
    assert middle.left_href == "?cols=c,d,b"
    assert middle.right_href == "?cols=d,b,c"
    assert last.right_href is None


def test_no_order_controls_for_a_single_movable_column() -> None:
    """One column after the sort stat has nothing to swap with."""
    picker = build_picker(
        {},
        _defs(AVAILABLE),
        AVAILABLE,
        ["a", "b"],
        customised=True,
        reset_href="?",
        order_href=lambda cols: cols,
    )
    assert picker.order == ()


def test_customised_checkboxes_list_shown_stats_first_in_order() -> None:
    """Applying the checkboxes keeps the chosen order."""
    picker = build_picker(
        {},
        _defs(AVAILABLE),
        AVAILABLE,
        ["a", "e", "c"],
        customised=True,
        reset_href="?",
    )
    assert [c.key for c in picker.choices][:3] == ["a", "e", "c"]


def test_saved_default_order_and_old_default_without_order() -> None:
    """Saved keys keep their order; an old default is just a list in its own order."""
    assert choose_columns("c,a,b", AVAILABLE, "d")[0] == ["d", "c", "a", "b"]
    assert choose_columns("a,b", AVAILABLE, "c")[0] == ["c", "a", "b"]


@pytest.mark.django_db
@pytest.mark.usefixtures("recorded_manifest")
def test_page_renders_move_links_and_url_order_is_used(client: Client) -> None:
    """The panel shows move links; the URL order drives the table order."""
    keys = TABS[3].headline
    TestPage()._data()  # reuse the fixture builder
    response = client.get(
        "/leaderboards/",
        {"category": "efficiency", "cols": f"{keys[3]},{keys[2]}"},
    )
    html = squash(response.content.decode())
    assert f'aria-label="Move Label {keys[2]} left"' in html
    assert f'aria-label="Move Label {keys[3]} right"' in html
    assert f'aria-label="Move Label {keys[3]} left"' not in html
    board = build_team_leaderboard(
        {"category": "efficiency", "cols": f"{keys[3]},{keys[2]}"}
    )
    assert board.table is not None
    labels = [c.label for c in board.table.primary_columns]
    assert labels[2:] == [keys[0][-5:], keys[3][-5:], keys[2][-5:]]
