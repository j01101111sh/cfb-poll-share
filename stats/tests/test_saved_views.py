"""Tests for saved leaderboard views: service rules, the menu and the views."""

import pytest
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied
from django.test import Client

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from stats.models import SavedLeaderboardView, StatEntity
from stats.services.leaderboard_tabs import PLAYER_TABS, TABS
from stats.services.saved_views import (
    MAX_VIEWS,
    InvalidSavedViewError,
    SavedViewNotFoundError,
    create_view,
    delete_view,
    rename_view,
    saved_views,
    view_url,
)
from stats.tests.factories import (
    SavedLeaderboardViewFactory,
    SeasonFactory,
    StatDefinitionFactory,
    TeamFactory,
    TeamSeasonFactory,
    TeamSeasonStatFactory,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]

EFF = TABS[3]
POSTED = {"season": "2025", "conference": "7", "dir": "asc", "evil": "x"}


def _team_board() -> None:
    """Create a team with the efficiency headline stats so the board has rows."""
    season = SeasonFactory.create(year=2025)
    team_season = TeamSeasonFactory.create(
        season=season, team=TeamFactory.create(school="Alpha")
    )
    for key in EFF.headline:
        stat = StatDefinitionFactory.create(
            key=key, entity=StatEntity.TEAM, source_field=key, short_label=key[-5:]
        )
        TeamSeasonStatFactory.create(
            team_season=team_season, stat_definition=stat, value=10
        )


def _client(user: object) -> Client:
    """Return a client signed in as ``user``."""
    client = Client()
    assert client.login(
        username=getattr(user, "username", ""), password=DEFAULT_PASSWORD
    )
    return client


class TestService:
    """Creating, reading, renaming and deleting."""

    def test_create_keeps_checked_settings_only(self) -> None:
        """Only known settings and valid stat keys are stored."""
        user = UserFactory.create()
        view = create_view(
            user,
            "  SEC  efficiency ",
            "team",
            "efficiency",
            f"zzz,{EFF.headline[0]}",
            {**POSTED, "category": "efficiency"},
        )
        assert view.name == "SEC efficiency"
        assert view.columns == [EFF.headline[0]]
        assert view.filters == {"season": "2025", "conference": "7", "dir": "asc"}

    def test_url_round_trips_and_ignores_stale_keys(self) -> None:
        """Opening a view rebuilds the address and drops keys that vanished."""
        view = SavedLeaderboardViewFactory.create(
            filters={"season": "2025", "bogus": "1"},
            columns=[EFF.headline[0], "team.gone"],
        )
        url = view_url(view)
        assert url.startswith("/leaderboards/?")
        assert "season=2025" in url
        assert "bogus" not in url
        assert f"cols={EFF.headline[0]}" in url
        assert "gone" not in url

    def test_unknown_category_falls_back_to_the_board(self) -> None:
        """A tab that no longer exists does not break the link."""
        view = SavedLeaderboardViewFactory.create(category="vanished", columns=["x"])
        url = view_url(view)
        assert "category" not in url
        assert "cols" not in url

    def test_player_view_opens_the_player_board(self) -> None:
        """A player view points at the player leaderboard."""
        tab = PLAYER_TABS[0]
        view = SavedLeaderboardViewFactory.create(
            board="player", category=tab.slug, columns=[tab.headline[0]]
        )
        assert view_url(view).startswith("/leaderboards/players/?")

    def test_rejects_bad_input(self) -> None:
        """Empty, long and duplicate names and unknown boards are refused."""
        user = UserFactory.create()
        with pytest.raises(InvalidSavedViewError):
            create_view(user, "  ", "team", "efficiency", "", {})
        with pytest.raises(InvalidSavedViewError):
            create_view(user, "x" * 61, "team", "efficiency", "", {})
        with pytest.raises(InvalidSavedViewError):
            create_view(user, "ok", "league", "efficiency", "", {})
        create_view(user, "Same", "team", "efficiency", "", {})
        with pytest.raises(InvalidSavedViewError):
            create_view(user, "same", "team", "efficiency", "", {})

    def test_same_name_is_fine_for_another_member(self) -> None:
        """Names are unique per member, not globally."""
        create_view(UserFactory.create(), "Same", "team", "efficiency", "", {})
        create_view(UserFactory.create(), "Same", "team", "efficiency", "", {})
        assert SavedLeaderboardView.objects.count() == 2

    def test_limit(self) -> None:
        """A member keeps at most ``MAX_VIEWS`` views."""
        user = UserFactory.create()
        SavedLeaderboardViewFactory.create_batch(MAX_VIEWS, user=user)
        with pytest.raises(InvalidSavedViewError):
            create_view(user, "one more", "team", "efficiency", "", {})

    def test_anonymous_cannot_save(self) -> None:
        """A visitor is denied and sees no views."""
        with pytest.raises(PermissionDenied):
            create_view(AnonymousUser(), "x", "team", "efficiency", "", {})
        assert saved_views(AnonymousUser()) == []
        assert saved_views(None) == []

    def test_rename_and_delete_are_owner_only(self) -> None:
        """Another member's view looks like it does not exist."""
        view = SavedLeaderboardViewFactory.create()
        other = UserFactory.create()
        with pytest.raises(SavedViewNotFoundError):
            rename_view(other, view.pk, "Mine now")
        with pytest.raises(SavedViewNotFoundError):
            delete_view(other, view.pk)
        renamed = rename_view(view.user, view.pk, "New name")
        assert renamed.name == "New name"
        delete_view(view.user, view.pk)
        assert not SavedLeaderboardView.objects.exists()

    def test_rename_to_an_existing_name_is_refused(self) -> None:
        """Renaming cannot collide with the member's other view."""
        a = SavedLeaderboardViewFactory.create(name="A")
        SavedLeaderboardViewFactory.create(user=a.user, name="B")
        with pytest.raises(InvalidSavedViewError):
            rename_view(a.user, a.pk, "b")
        assert rename_view(a.user, a.pk, "A").name == "A"

    def test_listing_is_scoped_and_limited(self) -> None:
        """Each member sees only their own, by name, up to the limit."""
        user = UserFactory.create()
        SavedLeaderboardViewFactory.create(user=user, name="B")
        SavedLeaderboardViewFactory.create(user=user, name="A")
        SavedLeaderboardViewFactory.create()
        assert [v.name for v in saved_views(user)] == ["A", "B"]
        assert len(saved_views(user, 1)) == 1


class TestViews:
    """The pages and POST endpoints."""

    def test_save_view_post(self) -> None:
        """Saving stores the view and returns to the board."""
        user = UserFactory.create()
        response = _client(user).post(
            "/leaderboards/views/save/",
            {
                "board": "team",
                "category": "efficiency",
                "cols": EFF.headline[0],
                "season": "2025",
                "name": "Mine",
            },
        )
        assert response.status_code == 302
        assert response["Location"].startswith("/leaderboards/?")
        assert SavedLeaderboardView.objects.get(user=user).name == "Mine"

    def test_bad_name_shows_an_error_and_saves_nothing(self) -> None:
        """An empty name is refused with a message."""
        user = UserFactory.create()
        response = _client(user).post(
            "/leaderboards/views/save/",
            {"board": "team", "category": "efficiency", "name": ""},
            follow=True,
        )
        assert "Give the view a name." in response.content.decode()
        assert not SavedLeaderboardView.objects.exists()

    def test_menu_lists_views_for_the_owner_only(self) -> None:
        """The account menu on any page shows the member's views."""
        view = SavedLeaderboardViewFactory.create(name="SEC passing")
        mine = _client(view.user).get("/leaderboards/").content.decode()
        assert "SEC passing" in mine
        other = _client(UserFactory.create()).get("/leaderboards/").content.decode()
        assert "SEC passing" not in other
        assert "SEC passing" not in Client().get("/leaderboards/").content.decode()

    def test_board_offers_the_form_to_members_only(self) -> None:
        """The save form shows on the leaderboard for members, not visitors."""
        _team_board()
        page = "/leaderboards/?category=efficiency"
        member = _client(UserFactory.create()).get(page).content.decode()
        assert "Save this view" in member
        assert "Save this view" not in Client().get(page).content.decode()

    def test_manage_page_lists_only_own_views(self) -> None:
        """The manage page shows the owner's views."""
        view = SavedLeaderboardViewFactory.create(name="Keep me")
        SavedLeaderboardViewFactory.create(name="Not yours")
        body = _client(view.user).get("/leaderboards/views/").content.decode()
        assert "Keep me" in body
        assert "Not yours" not in body

    def test_rename_and_delete_post(self) -> None:
        """The owner can rename and delete."""
        view = SavedLeaderboardViewFactory.create()
        client = _client(view.user)
        assert (
            client.post(
                f"/leaderboards/views/{view.pk}/rename/", {"name": "Fresh"}
            ).status_code
            == 302
        )
        view.refresh_from_db()
        assert view.name == "Fresh"
        assert client.post(f"/leaderboards/views/{view.pk}/delete/").status_code == 302
        assert not SavedLeaderboardView.objects.exists()

    def test_other_user_gets_404(self) -> None:
        """Another member cannot rename or delete the view."""
        view = SavedLeaderboardViewFactory.create()
        client = _client(UserFactory.create())
        assert (
            client.post(
                f"/leaderboards/views/{view.pk}/rename/", {"name": "x"}
            ).status_code
            == 404
        )
        assert client.post(f"/leaderboards/views/{view.pk}/delete/").status_code == 404
        assert SavedLeaderboardView.objects.filter(pk=view.pk, name=view.name).exists()

    def test_staff_cannot_touch_another_members_view(self) -> None:
        """Staff get the same 404: views are private."""
        view = SavedLeaderboardViewFactory.create()
        staff = UserFactory.create(is_staff=True)
        assert (
            _client(staff).post(f"/leaderboards/views/{view.pk}/delete/").status_code
            == 404
        )

    @pytest.mark.parametrize(
        ("method", "path"),
        [
            ("get", "/leaderboards/views/"),
            ("post", "/leaderboards/views/save/"),
            ("post", "/leaderboards/views/1/rename/"),
            ("post", "/leaderboards/views/1/delete/"),
        ],
    )
    def test_anonymous_is_sent_to_sign_in(self, method: str, path: str) -> None:
        """A visitor is redirected to the login page."""
        response = getattr(Client(), method)(path)
        assert response.status_code == 302
        assert "login" in response["Location"]

    def test_get_is_not_allowed_on_changing_endpoints(self) -> None:
        """A link cannot change anything."""
        view = SavedLeaderboardViewFactory.create()
        client = _client(view.user)
        assert client.get("/leaderboards/views/save/").status_code == 405
        assert client.get(f"/leaderboards/views/{view.pk}/delete/").status_code == 405
