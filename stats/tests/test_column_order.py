"""Tests for reordering leaderboard columns (E14-04)."""

import pytest
from django.http import QueryDict
from django.test import Client

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.tests.support.layout import squash
from stats.models import LeaderboardColumnPreference, StatEntity
from stats.services.column_picker import apply_order, move_column
from stats.services.column_preferences import save_columns, saved_columns
from stats.services.leaderboard_tabs import TABS
from stats.services.team_leaderboard_page import (
    TeamLeaderboardView,
    build_team_leaderboard,
)
from stats.tests.factories import (
    LeaderboardColumnPreferenceFactory,
    SeasonFactory,
    StatDefinitionFactory,
    TeamFactory,
    TeamSeasonFactory,
    TeamSeasonStatFactory,
)
from stats.views.query_params import flatten_query

pytestmark = pytest.mark.django_db

EFF = TABS[3]
# Sorted stat first (the tab's first headline), then three more.
KEYS = list(EFF.headline)


def _board_data() -> None:
    """Create two teams with the efficiency headline stats, distinct labels."""
    season = SeasonFactory.create(year=2025)
    stats = [
        StatDefinitionFactory.create(
            key=key,
            entity=StatEntity.TEAM,
            source_field=key,
            short_label=f"S{index}",
            label=f"Label {index}",
        )
        for index, key in enumerate(KEYS)
    ]
    for value, school in ((10, "Alpha"), (5, "Bravo")):
        team_season = TeamSeasonFactory.create(
            season=season, team=TeamFactory.create(school=school)
        )
        for stat in stats:
            TeamSeasonStatFactory.create(
                team_season=team_season, stat_definition=stat, value=value
            )


def _shown(board: TeamLeaderboardView) -> list[str]:
    """Return the labels of the stat columns in table order."""
    assert board.table is not None
    return [c.label for c in board.table.primary_columns]


def test_move_column_swaps_neighbours_and_pins_the_first() -> None:
    """A stat swaps with its neighbour; position 0 and the ends do not move."""
    shown = ["s", "a", "b", "c"]
    assert move_column(shown, "b", -1) == ["s", "b", "a", "c"]
    assert move_column(shown, "b", 1) == ["s", "a", "c", "b"]
    assert move_column(shown, "a", -1) == shown  # would displace the sorted stat
    assert move_column(shown, "c", 1) == shown  # already last
    assert move_column(shown, "s", 1) == shown  # the sorted stat is pinned


def test_apply_order_keeps_known_order_and_adds_new_stats_last() -> None:
    """The form's checkboxes arrive in tab order; the member's order wins."""
    assert apply_order("a,b,c,d", "c,a") == "c,a,b,d"
    assert apply_order("a,c", "c,b,a") == "c,a"  # unticked b is dropped
    assert apply_order("a,b", "") == "a,b"


def test_form_submit_keeps_the_order_and_drops_the_order_field() -> None:
    """Checkboxes plus ``order`` become one ordered ``cols``."""
    query = QueryDict("cols=a&cols=b&cols=c&order=c,a&season=2025")
    assert flatten_query(query) == {"cols": "c,a,b", "season": "2025"}
    assert "order" not in flatten_query(QueryDict("order=a,b"))


def test_columns_follow_the_order_in_the_url() -> None:
    """The row stats appear in ``cols`` order, after the sorted stat."""
    _board_data()
    cols = ",".join([KEYS[3], KEYS[1], KEYS[2]])
    board = build_team_leaderboard({"category": "efficiency", "cols": cols})
    assert _shown(board)[-4:] == ["S0", "S3", "S1", "S2"]


def test_reordering_never_changes_sort_or_ranks() -> None:
    """The same teams come out at the same ranks whatever the column order."""
    _board_data()
    ranks = []
    for cols in (",".join(KEYS[1:]), ",".join(reversed(KEYS[1:]))):
        board = build_team_leaderboard({"category": "efficiency", "cols": cols})
        assert board.table is not None
        ranks.append([(row[0].value, row[1].value) for row in board.table.rows])
    assert ranks[0] == ranks[1]
    assert board.sort_label == "Label 0"


def test_unknown_keys_in_the_order_are_ignored() -> None:
    """Hand-edited keys never error and never show."""
    _board_data()
    cols = f"nonsense,{KEYS[2]},team.not_a_stat,{KEYS[1]}"
    board = build_team_leaderboard({"category": "efficiency", "cols": cols})
    assert _shown(board)[-3:] == ["S0", "S2", "S1"]


def test_move_links_set_cols_and_stop_at_the_ends() -> None:
    """Each movable column links to the swapped order; ends have no link."""
    _board_data()
    cols = ",".join(KEYS[1:])
    board = build_team_leaderboard({"category": "efficiency", "cols": cols})
    assert board.column_picker is not None
    ordered = board.column_picker.ordered
    assert [c.key for c in ordered] == KEYS
    assert ordered[0].pinned
    assert ordered[0].earlier_href is None
    assert ordered[0].later_href is None
    assert ordered[1].earlier_href is None  # next to the sorted stat
    assert ordered[3].later_href is None  # last
    later = ordered[1].later_href
    assert later is not None
    moved = ",".join([KEYS[0], KEYS[2], KEYS[1], KEYS[3]])
    assert f"cols={moved.replace(',', '%2C')}" in later
    assert "category=efficiency" in later


def test_move_links_work_from_the_default_columns() -> None:
    """With no ``cols`` in the URL, a move writes the full order into it."""
    _board_data()
    board = build_team_leaderboard({"category": "efficiency"})
    assert board.column_picker is not None
    earlier = board.column_picker.ordered[2].earlier_href
    assert earlier is not None
    assert "cols=" in earlier


def test_saved_order_is_stored_and_used() -> None:
    """Saving keeps the order; the board shows it without ``cols``."""
    _board_data()
    user = UserFactory.create()
    save_columns(user, "team", "efficiency", ",".join([KEYS[0], KEYS[3], KEYS[1]]))
    assert saved_columns(user, "team", "efficiency") == ",".join(
        [KEYS[0], KEYS[3], KEYS[1]]
    )
    board = build_team_leaderboard({"category": "efficiency"}, user)
    assert _shown(board)[-3:] == ["S0", "S3", "S1"]


def test_an_older_saved_default_keeps_its_membership_in_a_sensible_order() -> None:
    """A default saved before ordering existed lists stats in tab order; still fine."""
    _board_data()
    user = UserFactory.create()
    LeaderboardColumnPreferenceFactory.create(
        user=user, board="team", category="efficiency", columns=[KEYS[1], KEYS[2]]
    )
    board = build_team_leaderboard({"category": "efficiency"}, user)
    assert _shown(board)[-3:] == ["S0", "S1", "S2"]
    # A default naming a stat that no longer exists drops it quietly.
    LeaderboardColumnPreference.objects.filter(user=user).update(
        columns=["gone.stat", KEYS[2], KEYS[1]]
    )
    board = build_team_leaderboard({"category": "efficiency"}, user)
    assert _shown(board)[-3:] == ["S0", "S2", "S1"]


@pytest.mark.usefixtures("recorded_manifest")
class TestPage:
    """The rendered panel, and saving an order through the POST view."""

    def test_panel_lists_columns_with_labelled_move_links(self, client: Client) -> None:
        """Move links are real links with names, large targets and no inline style."""
        _board_data()
        cols = ",".join(KEYS[1:])
        response = client.get(
            "/leaderboards/", {"category": "efficiency", "cols": cols}
        )
        html = squash(response.content.decode())
        assert "Column order" in html
        assert 'aria-label="Move Label 1 later"' in html
        assert 'aria-label="Move Label 1 earlier"' not in html  # already first
        assert 'aria-label="Move Label 3 earlier"' in html
        assert "sorted stat" in html
        assert 'name="order"' in html

    def test_apply_form_keeps_a_custom_order(self, client: Client) -> None:
        """Submitting the checkboxes with ``order`` keeps the member's order."""
        _board_data()
        order = ",".join([KEYS[0], KEYS[3], KEYS[1]])
        response = client.get(
            "/leaderboards/",
            {"category": "efficiency", "cols": [KEYS[1], KEYS[3]], "order": order},
        )
        assert response.status_code == 200
        html = squash(response.content.decode())
        # Order is sorted stat, then Label 3, then Label 1: the first of the two
        # can only move later, the last only earlier.
        assert 'aria-label="Move Label 3 later"' in html
        assert 'aria-label="Move Label 3 earlier"' not in html
        assert 'aria-label="Move Label 1 earlier"' in html
        assert 'aria-label="Move Label 1 later"' not in html

    @pytest.mark.parametrize("who", ["anonymous", "member", "staff"])
    def test_saving_an_order_is_for_the_signed_in_member_only(
        self, client: Client, who: str
    ) -> None:
        """Anonymous is sent to login; members and staff save their own order."""
        other = UserFactory.create()
        LeaderboardColumnPreferenceFactory.create(
            user=other, board="team", category="efficiency", columns=[KEYS[1]]
        )
        user_id = None
        if who != "anonymous":
            user = UserFactory.create(staff=who == "staff")
            client.login(username=user.username, password=DEFAULT_PASSWORD)
            user_id = user.pk
        custom = ",".join([KEYS[3], KEYS[1], KEYS[2]])
        response = client.post(
            "/leaderboards/columns/",
            {
                "board": "team",
                "category": "efficiency",
                "cols": custom,
                "action": "save",
            },
        )
        assert response.status_code == 302
        mine = LeaderboardColumnPreference.objects.filter(user_id=user_id)
        if who == "anonymous":
            assert "login" in response["Location"]
            assert not mine.exists()
        else:
            assert mine.get().columns == [KEYS[3], KEYS[1], KEYS[2]]
        # The other member's default is never touched.
        assert LeaderboardColumnPreference.objects.get(user=other).columns == [KEYS[1]]
