"""Tests for the FEATURE_PLAYER_STATS toggle (#730): off hides every player surface."""

import pytest
from django.test import Client

from core.services import runtime_settings
from core.tests.support.layout import squash
from stats.models import LeaderboardBoard, PlayerSeason
from stats.services.profile_links import player_url
from stats.services.saved_views import saved_views
from stats.services.search import search
from stats.services.sync_game_stats import GAME_STATS
from stats.services.sync_player_season_stats import PLAYER_SEASON_STATS
from stats.services.sync_registry import PLAYERS, registry
from stats.tests.factories import (
    PlayerFactory,
    PlayerSeasonFactory,
    SavedLeaderboardViewFactory,
    TeamFactory,
    TeamSeasonFactory,
)

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]


@pytest.fixture
def off(monkeypatch: pytest.MonkeyPatch) -> None:
    """Turn player stats off for the test."""
    monkeypatch.setenv("FEATURE_PLAYER_STATS", "false")


def test_default_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """With no environment value and no saved row the feature is off."""
    monkeypatch.delenv("FEATURE_PLAYER_STATS")
    assert runtime_settings.get_bool("FEATURE_PLAYER_STATS") is False


@pytest.mark.parametrize(
    "path",
    ["/leaderboards/players/", "/leaderboards/players/export/"],
)
def test_player_boards_are_404_when_off(client: Client, off: None, path: str) -> None:
    """The player leaderboard and its export do not exist while the feature is off."""
    assert client.get(path).status_code == 404


def test_player_profile_is_404_when_off(client: Client, off: None) -> None:
    """A player profile returns 404 even though the player is stored."""
    player = PlayerSeasonFactory.create().player
    assert client.get(f"/players/{player.pk}/").status_code == 404


def test_player_board_is_served_when_on(client: Client) -> None:
    """The same board answers normally while the feature is on."""
    assert client.get("/leaderboards/players/").status_code == 200


def test_search_finds_only_teams_when_off(off: None) -> None:
    """Search skips players while off, and finds them again when it is on."""
    TeamFactory.create(school="Alabama")
    PlayerFactory.create(name="Alan Player")
    assert search("Ala").players == ()
    assert [hit.team.school for hit in search("Ala").teams] == ["Alabama"]


def test_search_finds_players_when_on() -> None:
    """The control for the off test: players match while the feature is on."""
    PlayerFactory.create(name="Alan Player")
    assert [hit.player.name for hit in search("Alan").players] == ["Alan Player"]


def test_search_page_says_teams_only_when_off(client: Client, off: None) -> None:
    """The box label, header link and empty state name only teams."""
    html = squash(client.get("/search/", {"q": "zzzz"}).content.decode())
    assert 'placeholder="Search teams"' in html
    assert 'aria-label="Search teams"' in html
    assert 'No teams match "zzzz".' in html
    assert "players" not in html.lower().split("<main")[1].split("</main>")[0]


def test_team_page_hides_the_roster_when_off(client: Client, off: None) -> None:
    """The team profile has no Players section or button, and no roster query."""
    team_season = TeamSeasonFactory.create(season__year=2025)
    PlayerSeasonFactory.create(team_season=team_season, player__name="Zed Hidden")
    html = client.get(f"/teams/{team_season.team.pk}/").content.decode()
    assert "Zed Hidden" not in html
    assert 'id="roster"' not in html
    assert 'href="#roster"' not in html


def test_team_board_has_no_players_tab_when_off(client: Client, off: None) -> None:
    """The team leaderboard drops its link to the player board."""
    html = client.get("/leaderboards/").content.decode()
    assert "/leaderboards/players/" not in html


def test_team_board_links_to_players_when_on(client: Client) -> None:
    """The control for the off test."""
    assert "/leaderboards/players/" in client.get("/leaderboards/").content.decode()


def test_no_player_profile_links_when_off(off: None) -> None:
    """Link helpers return nothing, so no page links to a 404."""
    assert player_url(1) is None


def test_saved_player_views_are_hidden_but_kept_when_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A saved player view is not offered while off, and returns when it is on."""
    view = SavedLeaderboardViewFactory.create(board=LeaderboardBoard.PLAYER)
    monkeypatch.setenv("FEATURE_PLAYER_STATS", "false")
    assert saved_views(view.user) == []
    monkeypatch.setenv("FEATURE_PLAYER_STATS", "true")
    assert len(saved_views(view.user)) == 1


def test_stored_player_data_survives_the_switch(off: None) -> None:
    """Switching off deletes nothing."""
    PlayerSeasonFactory.create()
    assert PlayerSeason.objects.count() == 1


def test_estimates_drop_the_player_calls_when_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Off removes the roster (1), player season stats (1) and player box scores (16).

    A full season is 18 calls cheaper and a single week 3 calls cheaper; the
    per-resource estimates follow the same switch.
    """
    on_season = registry.season_calls()
    on_game_stats = registry.calls_for(GAME_STATS, 2025)
    on_week = registry.get(GAME_STATS).effective_week_calls()
    assert registry.calls_for(PLAYERS, 2025) == 1
    monkeypatch.setenv("FEATURE_PLAYER_STATS", "false")
    assert on_season - registry.season_calls() == 18
    assert registry.calls_for(PLAYERS, 2025) == 0
    assert registry.calls_for(PLAYER_SEASON_STATS, 2025) == 0
    assert on_game_stats - registry.calls_for(GAME_STATS, 2025) == 16
    assert on_week - registry.get(GAME_STATS).effective_week_calls() == 1
