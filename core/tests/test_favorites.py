"""Tests for pinning teams, conferences and models and the personalized home."""

from datetime import UTC, datetime, timedelta

import pytest
from django.db import IntegrityError, connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from accounts.models import User
from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.models import Favorite
from core.services.favorites import (
    MAX_PER_KIND,
    FavoriteError,
    FavoriteKind,
    favorite_ids,
    is_favorite,
    set_favorite,
)
from core.services.home_favorites import build_favorites_home
from core.tests.factories.favorite import FavoriteFactory
from core.tests.support.layout import squash
from predictions.models import PickStatus
from predictions.tests.factories import (
    ModelWeekSummaryFactory,
    PickFactory,
    PredictiveModelFactory,
)
from stats.services.team_codes import team_path
from stats.tests.factories import (
    ConferenceFactory,
    GameFactory,
    TeamFactory,
    TeamSeasonFactory,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]

SOON = datetime.now(UTC) + timedelta(days=3)


def _login(client: Client) -> User:
    """Sign in a new member and return them."""
    user = UserFactory.create()
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return user


def test_pin_and_unpin_are_idempotent() -> None:
    """Pinning twice keeps one row; unpinning a missing pin is fine."""
    user = UserFactory.create()
    team = TeamFactory.create()
    assert set_favorite(user, FavoriteKind.TEAM, team.pk, pinned=True)
    assert set_favorite(user, FavoriteKind.TEAM, team.pk, pinned=True)
    assert Favorite.objects.filter(user=user).count() == 1
    assert is_favorite(user, FavoriteKind.TEAM, team.pk)
    assert not set_favorite(user, FavoriteKind.TEAM, team.pk, pinned=False)
    assert not set_favorite(user, FavoriteKind.TEAM, team.pk, pinned=False)
    assert not is_favorite(user, FavoriteKind.TEAM, team.pk)


def test_unknown_target_is_refused() -> None:
    """A pin on a missing team raises a member-safe error."""
    with pytest.raises(FavoriteError):
        set_favorite(UserFactory.create(), FavoriteKind.TEAM, 999_999, pinned=True)


def test_cap_per_kind() -> None:
    """A member cannot pin more than the cap of one kind."""
    user = UserFactory.create()
    for _ in range(MAX_PER_KIND):
        FavoriteFactory.create(user=user)
    with pytest.raises(FavoriteError):
        set_favorite(user, FavoriteKind.TEAM, TeamFactory.create().pk, pinned=True)
    # Another kind has its own allowance.
    assert set_favorite(
        user, FavoriteKind.CONFERENCE, ConferenceFactory.create().pk, pinned=True
    )


def test_database_requires_exactly_one_target() -> None:
    """The check constraint rejects a pin with no target or two."""
    user = UserFactory.create()
    with pytest.raises(IntegrityError):
        Favorite.objects.create(user=user)


def test_anonymous_has_no_favorites() -> None:
    """Anonymous visitors and None never have a pin."""
    assert not is_favorite(None, FavoriteKind.TEAM, 1)


def test_toggle_view_pins_and_is_private(client: Client) -> None:
    """The POST pins for the signed-in member only and redirects on site."""
    user = _login(client)
    other = UserFactory.create()
    team = TeamFactory.create()
    response = client.post(
        "/favorites/",
        {"kind": "team", "id": team.pk, "pinned": "1", "next": "/leaderboards/"},
    )
    assert response.status_code == 302
    assert response["Location"] == "/leaderboards/"
    assert favorite_ids(user).teams == (team.pk,)
    assert favorite_ids(other).teams == ()


def test_toggle_view_rejects_offsite_next_and_bad_input(client: Client) -> None:
    """An off-site ``next`` falls back to home; a bad kind is a 400."""
    _login(client)
    team = TeamFactory.create()
    response = client.post(
        "/favorites/",
        {"kind": "team", "id": team.pk, "pinned": "1", "next": "https://evil.example/"},
    )
    assert response["Location"] == "/"
    assert client.post("/favorites/", {"kind": "nope", "id": "1"}).status_code == 400


def test_toggle_view_needs_login_and_post(client: Client) -> None:
    """Anonymous visitors are sent to sign in; GET is not allowed."""
    assert client.post("/favorites/", {"kind": "team", "id": "1"}).status_code == 302
    _login(client)
    assert client.get("/favorites/").status_code == 405


def test_team_profile_shows_pin_buttons_to_members_only(client: Client) -> None:
    """Members see Pin on a team page; anonymous visitors do not."""
    team_season = TeamSeasonFactory.create()
    url = team_path(team_season.team)
    assert "Pin team" not in squash(client.get(url).content.decode())
    _login(client)
    html = squash(client.get(url).content.decode())
    assert "Pin team" in html
    assert team_season.conference is not None
    assert f"Pin {team_season.conference.name}" in html


def test_model_page_pin_button(client: Client) -> None:
    """A member can pin a model from its page and then sees Unpin."""
    user = _login(client)
    model = PredictiveModelFactory.create()
    assert "Pin model" in squash(client.get(f"/models/{model.slug}/").content.decode())
    set_favorite(user, FavoriteKind.MODEL, model.pk, pinned=True)
    assert "Unpin model" in squash(
        client.get(f"/models/{model.slug}/").content.decode()
    )


def test_home_shows_pinned_games_with_picks(client: Client) -> None:
    """A pinned team's upcoming game lists the picks of pinned and own models only."""
    user = _login(client)
    game = GameFactory.create(start_date=SOON)
    pinned_model = PredictiveModelFactory.create(name="Pinned one")
    stranger = PredictiveModelFactory.create(name="Stranger")
    for model in (pinned_model, stranger):
        PickFactory.create(model=model, game=game, status=PickStatus.PICK)
    FavoriteFactory.create(user=user, team=game.home_team_season.team)
    set_favorite(user, FavoriteKind.MODEL, pinned_model.pk, pinned=True)
    html = squash(client.get("/").content.decode())
    assert "Pinned one" in html
    assert "Stranger" not in html
    assert game.home_team_season.team.school in html


def test_home_conference_pin_finds_games(client: Client) -> None:
    """Pinning a conference lists games of its teams."""
    user = _login(client)
    game = GameFactory.create(start_date=SOON)
    FavoriteFactory.create(
        user=user, team=None, conference=game.away_team_season.conference
    )
    home = build_favorites_home(user)
    assert [g.matchup for g in home.games] == [
        f"{game.away_team_season.team.school} at {game.home_team_season.team.school}"
    ]


def test_pins_are_private(client: Client) -> None:
    """Another member's pins never show on my home page."""
    game = GameFactory.create(start_date=SOON)
    FavoriteFactory.create(team=game.home_team_season.team)
    _login(client)
    html = squash(client.get("/").content.decode())
    assert "Nothing pinned yet" in html
    assert game.home_team_season.team.school not in html


def test_own_models_weekly_record(client: Client) -> None:
    """The member's own model shows its latest graded week."""
    user = _login(client)
    model = PredictiveModelFactory.create(owner=user, name="Mine")
    latest = ModelWeekSummaryFactory.create(
        model=model, week=3, graded=10, su_correct=7
    )
    ModelWeekSummaryFactory.create(model=model, season=latest.season, week=2, graded=5)
    html = squash(client.get("/").content.decode())
    assert "7 of 10 correct" in html


def test_group_updates_list_other_members_public_models(client: Client) -> None:
    """Shared models by others show; link-only and own models do not."""
    user = _login(client)
    PredictiveModelFactory.create(name="Shared one", visibility="instance_public")
    PredictiveModelFactory.create(name="Hidden one")
    PredictiveModelFactory.create(
        owner=user, name="My public", visibility="instance_public"
    )
    html = squash(client.get("/").content.decode())
    assert "Shared one" in html
    assert "Hidden one" not in html
    assert "New from the group" in html


def test_anonymous_home_has_no_dashboard(client: Client) -> None:
    """Visitors get the normal home page."""
    html = client.get("/").content.decode()
    assert "Your dashboard" not in html


def test_home_query_count_is_bounded(client: Client) -> None:
    """More pins, games, picks and models do not add queries."""
    user = _login(client)

    def populate(count: int) -> None:
        """Add ``count`` pinned games with picks and own models."""
        for _ in range(count):
            game = GameFactory.create(start_date=SOON)
            FavoriteFactory.create(user=user, team=game.home_team_season.team)
            PickFactory.create(game=game)
            PredictiveModelFactory.create(owner=user)

    populate(2)
    client.get("/")
    with CaptureQueriesContext(connection) as few:
        client.get("/")
    populate(4)
    with CaptureQueriesContext(connection) as many:
        client.get("/")
    assert len(many) == len(few)


def test_home_links_pinned_games_to_their_game_page(client: Client) -> None:
    """A pinned team's upcoming game links to its page, time decided or not."""
    user = _login(client)
    game = GameFactory.create(start_date=SOON, start_time_tbd=True)
    FavoriteFactory.create(user=user, team=game.home_team_season.team)
    html = client.get("/").content.decode()
    assert f'href="{reverse("stats:game-page", args=[game.pk])}"' in html
