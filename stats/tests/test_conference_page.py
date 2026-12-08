"""Tests for the conference strength page: access, sorting and markup."""

import pytest
from django.test import Client

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from stats.tests.factories import (
    ConferenceFactory,
    GameFactory,
    SeasonFactory,
    TeamFactory,
    TeamSeasonFactory,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]

URL = "/conferences/"


def _data() -> None:
    """Create two conferences where Big beats Little 2-0 outside the league."""
    season = SeasonFactory.create(year=2025)
    big = ConferenceFactory.create(name="Big Conf")
    little = ConferenceFactory.create(name="Little Conf")
    teams = [
        TeamSeasonFactory.create(
            season=season, conference=conf, team=TeamFactory.create(school=name)
        )
        for conf, name in ((big, "Bigtown"), (little, "Littleton"))
    ]
    for _ in range(2):
        GameFactory.create(
            season=season,
            home_team_season=teams[0],
            away_team_season=teams[1],
            home_points=30,
            away_points=3,
            completed=True,
        )


@pytest.mark.parametrize("who", ["anonymous", "user", "staff"])
def test_everyone_can_view(client: Client, who: str) -> None:
    """The table is public data, so there is no owner or other-user case."""
    if who != "anonymous":
        user = UserFactory.create(staff=who == "staff")
        client.login(username=user.username, password=DEFAULT_PASSWORD)
    _data()
    assert client.get(URL).status_code == 200


def test_rows_are_ranked_and_sortable(client: Client) -> None:
    """Strength sorts high to low by default and the headings are links."""
    _data()
    html = client.get(URL).content.decode()
    assert html.index("Big Conf") < html.index("Little Conf")
    assert "100.0%" in html
    assert "+27.0" in html
    assert "?sort=strength&amp;dir=asc" in html
    ascending = client.get(URL, {"sort": "strength", "dir": "asc"}).content.decode()
    assert ascending.index("Little Conf") < ascending.index("Big Conf")


def test_unknown_parameters_fall_back(client: Client) -> None:
    """A hand-edited URL never raises."""
    _data()
    response = client.get(URL, {"season": "1066", "sort": "nope", "dir": "x"})
    assert response.status_code == 200
    assert "Big Conf" in response.content.decode()


def test_empty_database_shows_no_table(client: Client) -> None:
    """With no seasons the page still renders."""
    assert client.get(URL).status_code == 200
