"""Tests for the team and player leaderboard exports (E11-05)."""

import csv
import io
import json
import re

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.tests.support.exports import read_stream
from stats.models import Conference, Season, StatDefinition, StatEntity
from stats.services import leaderboard_export
from stats.tests.factories import (
    ConferenceFactory,
    PlayerFactory,
    PlayerSeasonFactory,
    PlayerSeasonStatFactory,
    SeasonFactory,
    StatDefinitionFactory,
    TeamFactory,
    TeamSeasonFactory,
    TeamSeasonStatFactory,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]

TEAM_URL = reverse("stats:leaderboard-export")
PLAYER_URL = reverse("stats:player-leaderboard-export")


def _login(who: str) -> Client:
    """Return a client signed in as an ordinary or staff member, or anonymous."""
    client = Client()
    if who != "anonymous":
        user = UserFactory.create(is_staff=who == "staff")
        client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def _teams(count: int = 3) -> None:
    """Create ``count`` ranked teams on the efficiency tab, best first."""
    stat = StatDefinitionFactory.create(
        key="team.off_ppa", source_field="ppa", short_label="Off PPA", decimals=2
    )
    season = SeasonFactory.create(year=2025)
    big = ConferenceFactory.create(name="Big Test")
    other = ConferenceFactory.create(name="Other")
    for index in range(count):
        ts = TeamSeasonFactory.create(
            season=season,
            team=TeamFactory.create(school=f"Team {index}"),
            conference=big if index % 2 == 0 else other,
        )
        TeamSeasonStatFactory.create(
            team_season=ts, stat_definition=stat, value=0.5 - index / 10
        )


def _players() -> None:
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


@pytest.mark.parametrize("url", [TEAM_URL, PLAYER_URL])
@pytest.mark.parametrize(
    ("who", "status"), [("anonymous", 302), ("user", 200), ("staff", 200)]
)
def test_access(url: str, who: str, status: int) -> None:
    """Leaderboard data is public on the page, but exports need an account.

    There is no owner case: a leaderboard belongs to nobody.
    """
    assert _login(who).get(url).status_code == status


def test_team_csv_has_every_ranked_team_in_order() -> None:
    """Rows are ranked, carry raw numbers, and name the stat columns by key."""
    _teams()
    response = _login("user").get(TEAM_URL, {"category": "efficiency"})
    assert response["Content-Type"].startswith("text/csv")
    rows = list(csv.DictReader(io.StringIO(read_stream(response))))
    assert [r["team"] for r in rows] == ["Team 0", "Team 1", "Team 2"]
    assert [r["rank"] for r in rows] == ["1", "2", "3"]
    assert rows[0]["team.off_ppa"] == "0.5"
    assert rows[0]["conference"] == "Big Test"


def test_filters_and_sort_direction_apply() -> None:
    """The page's conference filter and ``dir`` narrow and reorder the export."""
    _teams(4)
    conference = Conference.objects.get(name="Other")
    response = _login("user").get(
        TEAM_URL,
        {"category": "efficiency", "conference": conference.pk, "format": "json"},
    )
    assert [r["team"] for r in json.loads(read_stream(response))] == [
        "Team 1",
        "Team 3",
    ]
    reversed_rows = json.loads(
        read_stream(
            _login("user").get(
                TEAM_URL, {"category": "efficiency", "dir": "asc", "format": "json"}
            )
        )
    )
    assert [r["team"] for r in reversed_rows] == [
        "Team 3",
        "Team 2",
        "Team 1",
        "Team 0",
    ]


def test_every_page_is_exported(monkeypatch: pytest.MonkeyPatch) -> None:
    """More rows than one query page still come out whole and in order."""
    monkeypatch.setattr(leaderboard_export, "MAX_PAGE_SIZE", 2)
    _teams(5)
    response = _login("user").get(
        TEAM_URL, {"category": "efficiency", "format": "ndjson"}
    )
    lines = read_stream(response).splitlines()
    assert [json.loads(line)["team"] for line in lines] == [
        f"Team {i}" for i in range(5)
    ]


def test_query_count_does_not_grow_with_rows() -> None:
    """Rows are fetched a page at a time, so 3 rows and 30 rows cost the same."""
    _teams(3)
    client = _login("user")
    read_stream(
        client.get(TEAM_URL, {"category": "efficiency"})
    )  # warm per-process caches
    with CaptureQueriesContext(connection) as small:
        read_stream(client.get(TEAM_URL, {"category": "efficiency"}))
    stat = StatDefinition.objects.get(key="team.off_ppa")
    season = Season.objects.get(year=2025)
    for index in range(27):
        ts = TeamSeasonFactory.create(
            season=season, team=TeamFactory.create(school=f"More {index}")
        )
        TeamSeasonStatFactory.create(team_season=ts, stat_definition=stat, value=-index)
    with CaptureQueriesContext(connection) as large:
        body = read_stream(client.get(TEAM_URL, {"category": "efficiency"}))
    assert len(body.splitlines()) == 31
    assert len(large) == len(small)


def test_no_data_exports_only_the_header() -> None:
    """An empty warehouse is a valid, empty file, not an error."""
    response = _login("user").get(TEAM_URL, {"format": "json"})
    assert json.loads(read_stream(response)) == []
    assert read_stream(_login("user").get(TEAM_URL)).startswith("rank,team,conference")


def test_player_export_has_team_and_position_columns() -> None:
    """Player rows add the team, and the filename names the entity and season."""
    _players()
    response = _login("user").get(PLAYER_URL, {"format": "json"})
    rows = json.loads(read_stream(response))
    assert [r["player"] for r in rows] == ["Quinn", "Rex"]
    assert rows[0]["team"] == "Quinn U"
    assert rows[0]["player.passing_yards"] == 3000
    disposition = response["Content-Disposition"]
    assert "player-leaderboard-" in disposition
    assert "-2025-" in disposition
    assert disposition.endswith('.json"')


def test_bad_parameters_fall_back_like_the_page() -> None:
    """A stale season, stat or division never raises."""
    _teams()
    response = _login("user").get(
        TEAM_URL,
        {
            "season": "1900",
            "stat": "nope",
            "division": "x",
            "conference": "zz",
            "minimum": "-4",
            "show_all": "1",
            "dir": "sideways",
        },
    )
    assert response.status_code == 200
    assert len(read_stream(response).splitlines()) >= 1


def test_filename_timestamp_is_utc() -> None:
    """The name ends in a UTC stamp such as ``20250906T200509Z``."""
    _teams()
    name = _login("user").get(TEAM_URL)["Content-Disposition"]
    stamp = name.split("-")[-1].removesuffix('.csv"')
    assert re.fullmatch(r"\d{8}T\d{6}Z", stamp)
