"""Tests for the team game log export (E11-05)."""

import csv
import io
import json
from datetime import UTC, datetime, timedelta

import pytest
from django.test import Client
from django.urls import reverse

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.tests.support.exports import read_stream
from stats.models import TeamSeason
from stats.tests.factories import (
    GameFactory,
    SeasonFactory,
    StatDefinitionFactory,
    TeamFactory,
    TeamGameStatFactory,
    TeamSeasonFactory,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]

KICKOFF = datetime(2025, 9, 1, 19, 0, tzinfo=UTC)


def _url(pk: int) -> str:
    """Return the export URL of team ``pk``."""
    return reverse("stats:team-game-log-export", args=[pk])


def _login(who: str) -> Client:
    """Return a client signed in as an ordinary or staff member, or anonymous."""
    client = Client()
    if who != "anonymous":
        user = UserFactory.create(is_staff=who == "staff")
        client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def _team(year: int = 2025) -> TeamSeason:
    """Create a team season with a win at home and a loss on the road."""
    stat = StatDefinitionFactory.create(
        key="team.total_yards", source_field="totalYards", short_label="Yards"
    )
    team = TeamSeasonFactory.create(
        season=SeasonFactory.create(year=year),
        team=TeamFactory.create(school="Alpha"),
    )
    for week, home, points, yards in (
        (1, True, (30, 10), 400),
        (2, False, (10, 20), 200),
    ):
        other = TeamSeasonFactory.create(
            season=team.season, team=TeamFactory.create(school=f"Opp {week}")
        )
        sides = (
            {"home_team_season": team, "away_team_season": other}
            if home
            else {"home_team_season": other, "away_team_season": team}
        )
        game = GameFactory.create(
            season=team.season,
            week=week,
            start_date=KICKOFF + timedelta(days=7 * week),
            completed=True,
            home_points=points[0] if home else points[1],
            away_points=points[1] if home else points[0],
            **sides,
        )
        TeamGameStatFactory.create(
            game=game, team_season=team, stat_definition=stat, value=yards
        )
    return team


@pytest.mark.parametrize(
    ("who", "status"), [("anonymous", 302), ("user", 200), ("staff", 200)]
)
def test_access(who: str, status: int) -> None:
    """Members and staff may export; anonymous visitors are sent to sign in."""
    team = _team()
    assert _login(who).get(_url(team.team_id)).status_code == status


def test_unknown_team_is_404() -> None:
    """A team that does not exist answers 404."""
    assert _login("user").get(_url(999999)).status_code == 404


def test_rows_are_games_from_the_team_side() -> None:
    """Each game is a row with opponent, venue, result, score and stored stats."""
    team = _team()
    response = _login("user").get(_url(team.team_id))
    rows = list(csv.DictReader(io.StringIO(read_stream(response))))
    assert [r["opponent"] for r in rows] == ["Opp 1", "Opp 2"]
    assert [r["venue"] for r in rows] == ["home", "away"]
    assert [r["result"] for r in rows] == ["win", "loss"]
    assert [(r["points_for"], r["points_against"]) for r in rows] == [
        ("30", "10"),
        ("10", "20"),
    ]
    assert [r["team.total_yards"] for r in rows] == ["400.0", "200.0"]
    assert rows[0]["kickoff_utc"].startswith("2025-09-08T19:00")
    assert f"team-{team.team_id}-game-log-2025-" in response["Content-Disposition"]


def test_season_parameter_picks_the_year_and_falls_back() -> None:
    """``season`` selects a year; an unknown one gives the latest."""
    team = _team(2025)
    older = TeamSeasonFactory.create(
        season=SeasonFactory.create(year=2024), team=team.team
    )
    assert older.season_id == 2024
    client = _login("user")
    empty = json.loads(
        read_stream(client.get(_url(team.team_id), {"season": 2024, "format": "json"}))
    )
    assert empty == []
    latest = json.loads(
        read_stream(client.get(_url(team.team_id), {"season": "zz", "format": "json"}))
    )
    assert len(latest) == 2


def test_team_with_no_season_exports_a_header_only() -> None:
    """A team with no stored season gives an empty file, not an error."""
    team = TeamFactory.create(school="Lonely")
    body = read_stream(_login("user").get(_url(team.pk)))
    assert body.startswith("season,season_type,week,")
    assert len(body.splitlines()) == 1
