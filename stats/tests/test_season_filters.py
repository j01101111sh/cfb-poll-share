"""Season filters are hidden while only one season of data is loaded (#819)."""

import pytest
from django.test import Client

from stats.services.loaded_seasons import has_multiple_seasons
from stats.tests.factories import (
    SeasonFactory,
    StatDefinitionFactory,
    TeamSeasonFactory,
    TeamSeasonStatFactory,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]

SEASON_SELECT = 'name="season"'


def _load(*years: int) -> None:
    """Store a team season, and one stat row for it, for each year."""
    definition = StatDefinitionFactory.create()
    for year in years:
        team_season = TeamSeasonFactory.create(season=SeasonFactory.create(year=year))
        TeamSeasonStatFactory.create(
            team_season=team_season, stat_definition=definition, value=1.0
        )


def test_flag_is_false_without_data() -> None:
    """An empty database has no season to choose between."""
    assert has_multiple_seasons() is False


def test_flag_needs_two_seasons_of_team_data() -> None:
    """One season is false; a second season with team data turns it true."""
    _load(2025)
    assert has_multiple_seasons() is False
    TeamSeasonFactory.create(season=SeasonFactory.create(year=2024))
    assert has_multiple_seasons() is True


def test_season_row_without_team_data_does_not_count() -> None:
    """A bare Season row is not loaded data."""
    _load(2025)
    SeasonFactory.create(year=2020)
    assert has_multiple_seasons() is False


@pytest.mark.parametrize("path", ["/leaderboards/", "/conferences/"])
def test_one_season_hides_the_control(client: Client, path: str) -> None:
    """With one season loaded, leaderboards and conferences show no picker."""
    _load(2025)
    body = client.get(path).content.decode()
    assert SEASON_SELECT not in body
    assert 'aria-label="Season"' not in body


@pytest.mark.parametrize(
    ("path", "marker"),
    [("/leaderboards/", 'name="season"'), ("/conferences/", 'aria-label="Season"')],
)
def test_two_seasons_show_the_control(client: Client, path: str, marker: str) -> None:
    """With two seasons loaded, each page's picker is still there."""
    _load(2025, 2024)
    assert marker in client.get(path).content.decode()


@pytest.mark.parametrize("path", ["/leaderboards/players/", "/matchup/"])
def test_one_season_hides_other_pages(client: Client, path: str) -> None:
    """The player leaderboard and matchup pages hide the picker too."""
    _load(2025)
    response = client.get(path)
    assert response.status_code == 200
    assert SEASON_SELECT not in response.content.decode()


def test_season_parameter_still_works_with_one_season(client: Client) -> None:
    """An old link with ?season= keeps working."""
    _load(2025)
    response = client.get("/leaderboards/", {"season": "2025"})
    assert response.status_code == 200
