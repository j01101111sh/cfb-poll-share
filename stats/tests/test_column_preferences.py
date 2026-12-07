"""Tests for saved default columns: service rules, page use and the POST view."""

import pytest
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied
from django.test import Client

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.tests.support.layout import squash
from stats.models import LeaderboardColumnPreference, StatEntity
from stats.services.column_picker import MAX_COLUMNS
from stats.services.column_preferences import (
    InvalidColumnPreferenceError,
    clear_columns,
    return_query,
    save_columns,
    saved_columns,
)
from stats.services.leaderboard_tabs import PLAYER_TABS, TABS
from stats.services.player_leaderboard_page import build_player_leaderboard
from stats.services.team_leaderboard_page import build_team_leaderboard
from stats.tests.factories import (
    LeaderboardColumnPreferenceFactory,
    PlayerSeasonFactory,
    PlayerSeasonStatFactory,
    SeasonFactory,
    StatDefinitionFactory,
    TeamFactory,
    TeamSeasonFactory,
    TeamSeasonStatFactory,
)

pytestmark = pytest.mark.django_db

EFF = TABS[3]
URL = "/leaderboards/columns/"


def _team_board() -> None:
    """Create two teams with the efficiency headline stats."""
    season = SeasonFactory.create(year=2025)
    stats = [
        StatDefinitionFactory.create(
            key=key,
            entity=StatEntity.TEAM,
            source_field=key,
            short_label=key[-5:],
            label=f"Label {key}",
        )
        for key in EFF.headline
    ]
    for i, school in enumerate(["Alpha", "Bravo"]):
        ts = TeamSeasonFactory.create(
            season=season, team=TeamFactory.create(school=school)
        )
        for stat in stats:
            TeamSeasonStatFactory.create(
                team_season=ts, stat_definition=stat, value=10 - i
            )


class TestService:
    """Saving, reading and clearing."""

    def test_save_then_read_round_trips(self) -> None:
        """Saved keys come back as a ``cols`` string, in order."""
        user = UserFactory.create()
        keys = save_columns(
            user, "team", "efficiency", f"{EFF.headline[2]},{EFF.headline[0]}"
        )
        assert keys == [EFF.headline[2], EFF.headline[0]]
        assert saved_columns(user, "team", "efficiency") == ",".join(keys)

    def test_saving_again_replaces_the_row(self) -> None:
        """One row per user, board and category."""
        user = UserFactory.create()
        save_columns(user, "team", "efficiency", EFF.headline[0])
        save_columns(user, "team", "efficiency", EFF.headline[1])
        assert LeaderboardColumnPreference.objects.filter(user=user).count() == 1
        assert saved_columns(user, "team", "efficiency") == EFF.headline[1]

    def test_preferences_are_per_board_and_category(self) -> None:
        """Team and player boards, and categories, do not share a default."""
        user = UserFactory.create()
        save_columns(user, "team", "efficiency", EFF.headline[0])
        save_columns(user, "player", "passing", PLAYER_TABS[0].headline[0])
        assert saved_columns(user, "team", "offense") is None
        assert saved_columns(user, "player", "efficiency") is None

    def test_unknown_keys_are_dropped_and_none_valid_is_refused(self) -> None:
        """Only the category's stats are kept; nothing valid is an error."""
        user = UserFactory.create()
        assert save_columns(user, "team", "efficiency", f"zzz,{EFF.headline[0]}") == [
            EFF.headline[0]
        ]
        with pytest.raises(InvalidColumnPreferenceError, match="valid stat"):
            save_columns(user, "team", "efficiency", "zzz")
        # A key from another category is not valid here.
        with pytest.raises(InvalidColumnPreferenceError):
            save_columns(user, "team", "efficiency", TABS[0].headline[0])

    def test_unknown_board_or_category_is_refused(self) -> None:
        """Bad board or category names never create a row."""
        user = UserFactory.create()
        with pytest.raises(InvalidColumnPreferenceError, match="board"):
            save_columns(user, "league", "efficiency", EFF.headline[0])
        with pytest.raises(InvalidColumnPreferenceError, match="category"):
            save_columns(user, "team", "nonsense", EFF.headline[0])
        assert not LeaderboardColumnPreference.objects.exists()

    def test_at_most_the_maximum_is_kept(self) -> None:
        """A long list is cut to MAX_COLUMNS."""
        user = UserFactory.create()
        keys = save_columns(user, "team", "offense", ",".join(TABS[0].stat_keys))
        assert len(keys) == MAX_COLUMNS

    def test_anonymous_cannot_save_or_clear_and_reads_nothing(self) -> None:
        """No account, no preference."""
        for viewer in (AnonymousUser(), None):
            with pytest.raises(PermissionDenied):
                save_columns(viewer, "team", "efficiency", EFF.headline[0])
            with pytest.raises(PermissionDenied):
                clear_columns(viewer, "team", "efficiency")
            assert saved_columns(viewer, "team", "efficiency") is None

    def test_clear_touches_only_the_users_own_row(self) -> None:
        """Another member's default survives."""
        mine, theirs = UserFactory.create(), UserFactory.create()
        save_columns(mine, "team", "efficiency", EFF.headline[0])
        save_columns(theirs, "team", "efficiency", EFF.headline[1])
        clear_columns(mine, "team", "efficiency")
        assert saved_columns(mine, "team", "efficiency") is None
        assert saved_columns(theirs, "team", "efficiency") == EFF.headline[1]
        clear_columns(mine, "team", "efficiency")  # nothing left; no error


class TestPage:
    """How the boards apply a saved default."""

    def test_saved_default_applies_without_cols(self) -> None:
        """No ``cols`` in the URL: the saved stat is in the row."""
        _team_board()
        user = UserFactory.create()
        save_columns(user, "team", "efficiency", EFF.headline[3])
        board = build_team_leaderboard({"category": "efficiency"}, user)
        assert board.table is not None
        assert [c.label for c in board.table.primary_columns][2:] == [
            EFF.headline[0][-5:],
            EFF.headline[3][-5:],
        ]
        assert board.column_picker is not None
        assert board.column_picker.customised
        assert board.column_picker.save is not None
        assert board.column_picker.save.using_saved
        # A saved default stays saved: the filter bar does not copy it into the URL.
        assert board.form.initial["cols"] == ""

    def test_url_cols_override_the_saved_default(self) -> None:
        """An explicit ``cols`` wins."""
        _team_board()
        user = UserFactory.create()
        save_columns(user, "team", "efficiency", EFF.headline[3])
        board = build_team_leaderboard(
            {"category": "efficiency", "cols": EFF.headline[1]}, user
        )
        assert board.table is not None
        assert board.table.primary_columns[-1].label == EFF.headline[1][-5:]
        assert board.column_picker is not None
        assert board.column_picker.save is not None
        assert not board.column_picker.save.using_saved
        assert board.column_picker.save.has_saved

    def test_other_users_and_anonymous_see_the_default(self) -> None:
        """A saved default is private to its owner; others have no save panel."""
        _team_board()
        save_columns(UserFactory.create(), "team", "efficiency", EFF.headline[3])
        other = UserFactory.create()
        for viewer in (other, None):
            board = build_team_leaderboard({"category": "efficiency"}, viewer)
            assert board.column_picker is not None
            assert not board.column_picker.customised
        anonymous = build_team_leaderboard({"category": "efficiency"})
        assert anonymous.column_picker is not None
        assert anonymous.column_picker.save is None

    def test_player_board_uses_the_saved_default_of_its_category(self) -> None:
        """The player board reads the player preference for the resolved tab."""
        passing = PLAYER_TABS[0]
        defs = [
            StatDefinitionFactory.create(
                key=key,
                entity=StatEntity.PLAYER,
                source_endpoint="stats/player/season",
                source_field=key,
                short_label=key[-5:],
            )
            for key in passing.headline
        ]
        ps = PlayerSeasonFactory.create(
            team_season=TeamSeasonFactory.create(season=SeasonFactory.create(year=2025))
        )
        for stat in defs:
            PlayerSeasonStatFactory.create(
                player_season=ps, stat_definition=stat, value=5
            )
        user = UserFactory.create()
        save_columns(user, "player", "passing", passing.headline[3])
        board = build_player_leaderboard({}, user)
        assert board.column_picker is not None
        assert board.column_picker.customised
        assert board.column_picker.save is not None
        assert board.column_picker.save.board == "player"
        assert board.column_picker.save.category == "passing"


@pytest.mark.usefixtures("recorded_manifest")
class TestView:
    """The POST view: owner, other user, staff and anonymous."""

    def _post(self, client: Client, **extra: str) -> int:
        """POST a save for the efficiency tab and return the status code."""
        data = {
            "board": "team",
            "category": "efficiency",
            "cols": EFF.headline[1],
            "action": "save",
            **extra,
        }
        return client.post(URL, data).status_code

    def _login(self, client: Client, *, staff: bool = False) -> int:
        """Log in a new user and return their id."""
        user = UserFactory.create(staff=staff)
        client.login(username=user.username, password=DEFAULT_PASSWORD)
        return user.pk

    def test_anonymous_is_sent_to_login_and_nothing_is_saved(
        self, client: Client
    ) -> None:
        """No account: redirect to the login page, no row."""
        response = client.post(URL, {"board": "team", "category": "efficiency"})
        assert response.status_code == 302
        assert "login" in response["Location"]
        assert not LeaderboardColumnPreference.objects.exists()

    @pytest.mark.parametrize("staff", [False, True])
    def test_member_saves_their_own_default_and_returns_to_the_board(
        self, client: Client, *, staff: bool
    ) -> None:
        """Owner and staff alike save for themselves only, then go back."""
        user_id = self._login(client, staff=staff)
        other = UserFactory.create()
        response = client.post(
            URL,
            {
                "board": "team",
                "category": "efficiency",
                "cols": EFF.headline[1],
                "season": "2025",
                "dir": "asc",
                "division": "evil",
                "stat": "team.off_ppa",
                "minimum": "-5",
                "next": "https://evil.example/",
                "action": "save",
            },
        )
        assert response.status_code == 302
        assert response["Location"] == (
            "/leaderboards/?category=efficiency&season=2025&stat=team.off_ppa&dir=asc"
        )
        pref = LeaderboardColumnPreference.objects.get()
        assert pref.user_id == user_id
        assert pref.columns == [EFF.headline[1]]
        assert not LeaderboardColumnPreference.objects.filter(user=other).exists()

    def test_clear_removes_only_the_members_row(self, client: Client) -> None:
        """Clearing deletes the member's default and leaves another member's."""
        user_id = self._login(client)
        other = UserFactory.create()
        for owner_id in (user_id, other.pk):
            LeaderboardColumnPreferenceFactory.create(
                user_id=owner_id, columns=[EFF.headline[0]]
            )
        assert self._post(client, action="clear") == 302
        assert list(
            LeaderboardColumnPreference.objects.values_list("user_id", flat=True)
        ) == [other.pk]

    def test_bad_input_saves_nothing_and_still_redirects_safely(
        self, client: Client
    ) -> None:
        """An unknown category or board is refused; the redirect stays on-site."""
        self._login(client)
        assert self._post(client, category="nonsense") == 302
        response = client.post(
            URL,
            {
                "board": "//evil.example",
                "category": "efficiency",
                "cols": EFF.headline[0],
            },
        )
        assert response.status_code == 302
        assert response["Location"] == "/leaderboards/?category=efficiency"
        assert not LeaderboardColumnPreference.objects.exists()

    def test_get_is_not_allowed(self, client: Client) -> None:
        """A link cannot change a preference."""
        self._login(client)
        assert client.get(URL).status_code == 405

    def test_signed_in_page_shows_the_save_buttons_and_anonymous_does_not(
        self, client: Client
    ) -> None:
        """The panel offers saving only to signed-in members."""
        _team_board()
        page = "/leaderboards/?category=efficiency"
        assert "Save as my default" not in client.get(page).content.decode()
        self._login(client)
        html = squash(client.get(page).content.decode())
        assert "Save as my default" in html
        assert "Clear my default" not in html
        self._post(client)
        html = squash(client.get(page).content.decode())
        assert "Clear my default" in html
        assert "your saved default" in html


def test_return_query_keeps_only_checked_settings() -> None:
    """Bad values and unknown keys are dropped; good ones are rebuilt."""
    posted = {
        "category": "efficiency",
        "season": "2025",
        "position": "QB",
        "conference": "x1",
        "division": "fcs",
        "stat": "team.off_ppa",
        "dir": "sideways",
        "minimum": "0",
        "show_all": "on",
        "next": "https://evil.example/",
        "cols": "a,b",
    }
    assert return_query(posted) == (
        "category=efficiency&season=2025&position=QB&division=fcs"
        "&stat=team.off_ppa&minimum=0&show_all=on"
    )
    assert return_query({"category": "//evil.example/x y"}) == ""
    assert return_query({}) == ""


@pytest.mark.django_db
def test_saved_default_keeps_the_order_of_the_columns() -> None:
    """A saved default round-trips in the order given, not the category's order."""
    user = UserFactory.create()
    keys = list(TABS[0].stat_keys[:3])
    reordered = [keys[2], keys[0], keys[1]]
    assert save_columns(user, "team", TABS[0].slug, ",".join(reordered)) == reordered
    assert saved_columns(user, "team", TABS[0].slug) == ",".join(reordered)
