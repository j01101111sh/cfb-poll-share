"""Tests for the team season and advanced stats sync."""

import logging
from collections.abc import Callable
from typing import Any

import pytest

from core.tests.support.cfbd_fixtures import JSONValue
from stats.models import StatDefinition, TeamSeasonStat
from stats.services import sync_team_season_stats as module
from stats.services.seed_stat_definitions import seed_stat_definitions
from stats.services.sync_registry import TEAMS, SyncContext, registry
from stats.services.sync_team_season_stats import (
    TEAM_SEASON_STATS,
    parse_advanced,
    parse_basic,
    parse_ratings,
    sync_team_season_stats,
)
from stats.tests.factories import SyncRunFactory, TeamFactory, TeamSeasonFactory

pytestmark = pytest.mark.django_db


class FakeClient:
    """Answers CFBD requests from recorded fixtures and counts the calls."""

    def __init__(self, bodies: dict[str, JSONValue]) -> None:
        """Remember the body to return for each endpoint."""
        self.bodies = bodies
        self.calls: list[tuple[str, dict[str, Any] | None]] = []

    def get(self, endpoint: str, params: dict[str, Any] | None = None) -> JSONValue:
        """Record the call and return the canned body."""
        self.calls.append((endpoint, params))
        return self.bodies[endpoint]


@pytest.fixture
def client(cfbd_fixture: Callable[[str], JSONValue]) -> FakeClient:
    """Return a fake client serving the example season stats."""
    return FakeClient(
        {
            "stats/season": cfbd_fixture("stats_season_example"),
            "stats/season/advanced": cfbd_fixture("stats_season_advanced_example"),
            "ratings/sp": cfbd_fixture("ratings_sp_example"),
        }
    )


@pytest.fixture(autouse=True)
def teams() -> None:
    """Seed the stat definitions and three team seasons for 2025."""
    seed_stat_definitions()
    for cfbd_id, school, alternates in [
        (101, "Home State", ["Home St"]),
        (102, "Coastal Tech", []),
        (103, "Valley A&M", []),
    ]:
        TeamSeasonFactory.create(
            team=TeamFactory.create(
                cfbd_id=cfbd_id, school=school, alternate_names=alternates
            ),
            season__year=2025,
        )


def _run(client: FakeClient, season: int = 2025, week: int | None = None) -> int:
    """Run the sync and return the rows it reports as written."""
    context = SyncContext(
        run=SyncRunFactory.create(season=season),
        client=client,  # ty: ignore[invalid-argument-type]  # test double for CfbdClient
        season=season,
        week=week,
    )
    return sync_team_season_stats(context).rows_upserted


def _value(school: str, key: str) -> float:
    """Return the stored value of ``key`` for ``school`` in 2025."""
    return TeamSeasonStat.objects.get(
        team_season__team__school=school,
        team_season__season_id=2025,
        stat_definition__key=key,
    ).value


def test_registered_after_teams() -> None:
    """The sync is a registered resource that runs after ``teams``."""
    spec = registry.get(TEAM_SEASON_STATS)
    assert spec.sync is sync_team_season_stats
    assert spec.depends_on == (TEAMS,)


def test_parse_basic_skips_unusable_rows() -> None:
    """Rows with no team, stat name or numeric value are dropped."""
    body: JSONValue = [
        {"team": "A", "statName": "games", "statValue": 3},
        {"team": "A", "statName": "bad", "statValue": "3"},
        {"team": "A", "statName": "worse", "statValue": True},
        {"statName": "games", "statValue": 3},
        "junk",
    ]
    assert parse_basic(body) == {"A": {"games": 3.0}}
    assert parse_basic({"not": "a list"}) == {}


def test_parse_advanced_flattens_to_dotted_paths() -> None:
    """Nested metrics become dotted paths and nulls are skipped."""
    body: JSONValue = [
        {
            "team": "A",
            "offense": {"ppa": 0.2, "havoc": {"total": 0.1}, "plays": None},
            "defense": {"ppa": 0.1},
            "other": {"ppa": 9},
        }
    ]
    assert parse_advanced(body) == {
        "A": {"offense.ppa": 0.2, "offense.havoc.total": 0.1, "defense.ppa": 0.1}
    }


def test_parse_ratings_skips_rows_without_a_team_or_rating() -> None:
    """Only rows with a school name and a numeric rating are kept."""
    body: JSONValue = [
        {"team": "A", "rating": 12.5},
        {"team": None, "rating": 0.0},
        {"team": "B", "rating": None},
    ]
    assert parse_ratings(body) == {"A": {"rating": 12.5}}


def test_first_sync_stores_basic_and_advanced_facts(client: FakeClient) -> None:
    """One run makes three calls and stores both kinds of stat, matching aliases."""
    written = _run(client)
    assert [call[0] for call in client.calls] == [
        "stats/season",
        "stats/season/advanced",
        "ratings/sp",
    ]
    assert all(call[1] == {"year": 2025} for call in client.calls)
    assert written == TeamSeasonStat.objects.count()
    assert _value("Home State", "team.total_yards") == 5400
    assert _value("Home State", "team.off_ppa") == 0.25  # via the "Home St" alias
    assert _value("Home State", "team.def_havoc_total") == 0.14
    assert _value("Home State", "team.off_avg_field_position") == 29.5
    assert _value("Coastal Tech", "team.turnovers_lost") == 14
    assert _value("Home State", "team.sp_rating") == 18.4
    assert _value("Coastal Tech", "team.sp_rating") == -2.1


def test_null_metric_and_outside_teams_are_not_stored(client: FakeClient) -> None:
    """A null metric stores nothing, and teams not in the season list are skipped."""
    _run(client)
    assert not TeamSeasonStat.objects.filter(
        team_season__team__school="Coastal Tech", stat_definition__key="team.def_ppa"
    ).exists()
    assert not TeamSeasonStat.objects.filter(
        team_season__team__school="Small College"
    ).exists()
    assert TeamSeasonStat.objects.filter(
        team_season__team__school="Valley A&M"
    ).exists()


def test_stored_rows_never_include_derived_stats(client: FakeClient) -> None:
    """Derived stats are computed in code, so no fact row points at one."""
    _run(client)
    assert not TeamSeasonStat.objects.filter(stat_definition__is_derived=True).exists()


def test_unchanged_resync_writes_nothing(client: FakeClient) -> None:
    """Re-running with the same source data writes no rows."""
    _run(client)
    before = set(TeamSeasonStat.objects.values_list("pk", "value"))
    assert _run(client) == 0
    assert set(TeamSeasonStat.objects.values_list("pk", "value")) == before


def test_changed_value_updates_only_that_row(client: FakeClient) -> None:
    """A changed figure is updated in place and nothing else is written."""
    _run(client)
    body = client.bodies["stats/season"]
    assert isinstance(body, list)
    for row in body:
        assert isinstance(row, dict)
        if row["team"] == "Home State" and row["statName"] == "totalYards":
            row["statValue"] = 5500
    assert _run(client) == 1
    assert _value("Home State", "team.total_yards") == 5500


def test_unknown_field_warns_once_per_endpoint(
    client: FakeClient, caplog: pytest.LogCaptureFixture
) -> None:
    """Fields with no definition are logged once, named, and not stored."""
    advanced_body = client.bodies["stats/season/advanced"]
    assert isinstance(advanced_body, list)
    first = advanced_body[0]
    assert isinstance(first, dict)
    offense = first["offense"]
    assert isinstance(offense, dict)
    offense["someNewAdvancedStat"] = 1.0  # a field CFBD might add later
    with caplog.at_level(logging.WARNING, logger=module.__name__):
        _run(client)
    messages = [
        r.getMessage() for r in caplog.records if "no StatDefinition" in r.message
    ]
    basic = [m for m in messages if m.startswith("CFBD stats/season has")]
    assert len(basic) == 1
    assert "someNewStat" in basic[0]
    advanced = [m for m in messages if "stats/season/advanced" in m]
    assert len(advanced) == 1
    assert "offense.someNewAdvancedStat" in advanced[0]


def test_deprecated_definition_is_not_synced(client: FakeClient) -> None:
    """A deprecated stat is treated as having no live definition."""
    StatDefinition.objects.filter(key="team.total_yards").update(deprecated=True)
    _run(client)
    assert not TeamSeasonStat.objects.filter(
        stat_definition__key="team.total_yards"
    ).exists()


def test_season_without_teams_makes_no_calls(client: FakeClient) -> None:
    """Without stored teams the sync stops before spending quota."""
    assert _run(client, season=2019) == 0
    assert client.calls == []


def test_other_seasons_are_untouched(client: FakeClient) -> None:
    """Syncing 2025 never rewrites another season's rows."""
    old = TeamSeasonFactory.create(
        team=TeamFactory.create(cfbd_id=101 + 1000, school="Home State"),
        season__year=2024,
    )
    definition = StatDefinition.objects.get(key="team.total_yards")
    TeamSeasonStat.objects.create(team_season=old, stat_definition=definition, value=1)
    _run(client)
    assert TeamSeasonStat.objects.get(team_season=old).value == 1
