"""Tests for the single conference page."""

import pytest
from django.test import Client
from django.urls import reverse

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from stats.models import Conference, TeamSeason
from stats.services.cfbd_client import CfbdClient
from stats.services.conference_detail import build_conference_detail
from stats.services.conference_page import build_conference_page
from stats.tests.factories import (
    ConferenceFactory,
    GameFactory,
    SeasonFactory,
    TeamFactory,
    TeamSeasonFactory,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]


def _url(conference: Conference) -> str:
    """Return the conference's page path."""
    return reverse("stats:conference-page", kwargs={"pk": conference.pk})


def _data() -> tuple[Conference, Conference]:
    """Create Big and Little for 2024-25; Mover plays for Little, then Big."""
    big = ConferenceFactory.create(name="Big Conf")
    little = ConferenceFactory.create(name="Little Conf")
    mover = TeamFactory.create(school="Mover", abbreviation="MOV")
    bigtown = TeamFactory.create(school="Bigtown", abbreviation="")
    littleton = TeamFactory.create(school="Littleton", abbreviation="LIT")
    for year, mover_conf in ((2024, little), (2025, big)):
        season = SeasonFactory.create(year=year)
        sides: dict[str, TeamSeason] = {
            team.school: TeamSeasonFactory.create(
                season=season, conference=conf, team=team
            )
            for team, conf in (
                (mover, mover_conf),
                (bigtown, big),
                (littleton, little),
            )
        }
        GameFactory.create(
            season=season,
            home_team_season=sides["Bigtown"],
            away_team_season=sides["Littleton"],
            home_points=30,
            away_points=3,
            completed=True,
        )
    return big, little


@pytest.mark.parametrize("who", ["anonymous", "user", "staff"])
def test_everyone_can_view(client: Client, who: str) -> None:
    """The page is public data, so there is no owner or other-user case."""
    if who != "anonymous":
        user = UserFactory.create(staff=who == "staff")
        client.login(username=user.username, password=DEFAULT_PASSWORD)
    big, _ = _data()
    assert client.get(_url(big)).status_code == 200


def test_missing_and_leagueless_conferences_are_404(client: Client) -> None:
    """Unknown ids, independents and conferences with no FBS teams have no page."""
    _data()
    independents = ConferenceFactory.create(name="FBS Independents")
    TeamSeasonFactory.create(conference=independents)
    empty = ConferenceFactory.create(name="Empty Conf")
    assert client.get("/conferences/999999/").status_code == 404
    assert client.get(_url(independents)).status_code == 404
    assert client.get(_url(empty)).status_code == 404


@pytest.mark.parametrize("season", [None, "1066", "nope"])
def test_season_falls_back_to_newest(season: str | None) -> None:
    """A missing or unknown season shows the newest one with teams."""
    big, _ = _data()
    params = {} if season is None else {"season": season}
    assert build_conference_detail(big.pk, params).season == 2025


def test_membership_follows_the_season(client: Client) -> None:
    """A team that moved appears only in the season it was in."""
    big, little = _data()
    for conference, season, present in (
        (big, "2025", True),
        (big, "2024", False),
        (little, "2024", True),
        (little, "2025", False),
    ):
        html = client.get(_url(conference), {"season": season}).content.decode()
        assert ("Mover" in html) is present


@pytest.mark.parametrize("season", [2024, 2025])
def test_header_matches_the_table_page(season: int) -> None:
    """Strength and rank are the same on both pages."""
    big, little = _data()
    table = build_conference_page({"season": str(season)}).table
    assert table is not None
    listed = {row[1].plain_text: (row[0].value, row[2].value) for row in table.rows}
    for conference in (big, little):
        page = build_conference_detail(conference.pk, {"season": str(season)})
        assert listed[conference.name] == (page.rank, page.strength)


def test_team_links_use_the_code_when_there_is_one(client: Client) -> None:
    """Members link to their canonical profile URL for the shown season."""
    big, _ = _data()
    html = client.get(_url(big)).content.decode()
    bigtown = TeamSeason.objects.get(season_id=2025, team__school="Bigtown").team
    assert 'href="/teams/MOV/?season=2025"' in html
    assert f'href="/teams/{bigtown.pk}/?season=2025"' in html


def test_members_sort_by_record_and_other_columns(client: Client) -> None:
    """Record sorts high to low by default, teams with no games stay last."""
    big, _ = _data()
    html = client.get(_url(big)).content.decode()
    assert html.index(">Bigtown</a>") < html.index(">Mover</a>")
    assert "+27.0" in html
    by_name = client.get(_url(big), {"sort": "team", "dir": "desc"}).content.decode()
    assert by_name.index(">Mover</a>") < by_name.index(">Bigtown</a>")
    flipped = client.get(_url(big), {"sort": "record", "dir": "asc"}).content.decode()
    assert flipped.index(">Bigtown</a>") < flipped.index(">Mover</a>")


def test_table_page_links_each_conference_but_independents(client: Client) -> None:
    """Every league row links to its page for the shown season."""
    big, little = _data()
    independents = ConferenceFactory.create(name="FBS Independents")
    TeamSeasonFactory.create(season_id=2025, conference=independents)
    html = client.get("/conferences/", {"season": "2025"}).content.decode()
    for conference in (big, little):
        assert f'href="{_url(conference)}?season=2025"' in html
    assert f'href="{_url(independents)}' not in html


def test_page_never_calls_cfbd(client: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    """A page request reads the warehouse only."""

    def fail(*args: object, **kwargs: object) -> None:
        """Fail if anything builds a CFBD client."""
        raise AssertionError("page requests must not use the CFBD client")

    monkeypatch.setattr(CfbdClient, "__init__", fail)
    big, _ = _data()
    assert client.get(_url(big)).status_code == 200
