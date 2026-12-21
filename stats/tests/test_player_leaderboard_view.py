"""Tests for the player leaderboard page: access, markup and htmx partials."""

import pytest
from django.test import Client
from django.urls import reverse

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.tests.support.layout import squash
from stats.models import StatEntity
from stats.tests.factories import (
    PlayerFactory,
    PlayerSeasonFactory,
    PlayerSeasonStatFactory,
    SeasonFactory,
    StatDefinitionFactory,
    TeamFactory,
    TeamSeasonFactory,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]

URL = "/leaderboards/players/"
PARTIAL = {"HX-Request-Type": "partial"}


def _data() -> None:
    """Create two ranked quarterbacks."""
    stat = StatDefinitionFactory.create(
        key="player.passing_yards",
        entity=StatEntity.PLAYER,
        source_endpoint="stats/player/season",
        source_field="yds",
        short_label="Pass Yds",
    )
    season = SeasonFactory.create(year=2025)
    for name, value in [("Quinn", 3000), ("Rex", 2000)]:
        team_season = TeamSeasonFactory.create(
            season=season, team=TeamFactory.create(school=f"{name} U")
        )
        player_season = PlayerSeasonFactory.create(
            player=PlayerFactory.create(name=name), team_season=team_season
        )
        PlayerSeasonStatFactory.create(
            player_season=player_season, stat_definition=stat, value=value
        )


@pytest.mark.parametrize("who", ["anonymous", "user", "staff"])
def test_everyone_can_view(client: Client, who: str) -> None:
    """The board is public data; there is no owner or other-user case."""
    if who != "anonymous":
        user = UserFactory.create(staff=who == "staff")
        client.login(username=user.username, password=DEFAULT_PASSWORD)
    _data()
    assert client.get(URL).status_code == 200


def test_url_name_resolves() -> None:
    """The route is named for the entity switch."""
    assert reverse("stats:player-leaderboards") == URL


def test_full_page_has_switch_tabs_position_filter_and_sort(client: Client) -> None:
    """A plain request renders every control as HTML, with players in the table."""
    _data()
    html = squash(client.get(URL).content.decode())
    assert "<html" in html
    assert "Player leaderboards" in html
    assert 'href="/leaderboards/"' in html
    assert "Passing" in html
    assert 'name="position"' in html
    assert "Quinn" in html
    assert 'aria-sort="descending"' in html


def test_conferences_tab_is_not_boosted(client: Client) -> None:
    """The Conferences tab navigates normally instead of swapping a full page (#811)."""
    html = squash(client.get(URL).content.decode())
    assert '<a href="/conferences/" hx-boost="false"' in html


def test_partial_swap_renders_only_the_region(client: Client) -> None:
    """Htmx gets the leaderboard region without the page shell."""
    _data()
    response = client.get(URL, {"position": "QB"}, headers=PARTIAL)
    html = response.content.decode()
    assert "<html" not in html
    assert 'id="leaderboard"' in html
    assert "Quinn" in html
    assert "HX-Request-Type" in response.headers["Vary"]


def test_team_board_links_to_players(client: Client) -> None:
    """The team board shows the Teams/Players switch with Teams current."""
    html = squash(client.get("/leaderboards/").content.decode())
    assert 'href="/leaderboards/players/"' in html
    assert "Team leaderboards" in html


def test_empty_state_without_data(client: Client) -> None:
    """With nothing synced the page says so instead of failing."""
    assert "No player stats yet" in client.get(URL).content.decode()
