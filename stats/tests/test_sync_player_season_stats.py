"""Tests for the player season stats sync."""

import logging
from collections.abc import Callable
from typing import Any

import pytest

from core.tests.support.cfbd_fixtures import JSONValue
from stats.models import PlayerSeasonStat
from stats.services.seed_stat_definitions import seed_stat_definitions
from stats.services.sync_player_season_stats import (
    PLAYER_SEASON_STATS,
    parse_player_stats,
    sync_player_season_stats,
)
from stats.services.sync_registry import PLAYERS, SyncContext, registry
from stats.tests.factories import (
    PlayerFactory,
    PlayerSeasonFactory,
    SyncRunFactory,
    TeamFactory,
    TeamSeasonFactory,
)

pytestmark = pytest.mark.django_db


class FakeClient:
    """Answers CFBD requests from a recorded fixture and counts the calls."""

    def __init__(self, body: JSONValue) -> None:
        """Remember the body to return."""
        self.body = body
        self.calls: list[tuple[str, dict[str, Any] | None]] = []

    def get(self, endpoint: str, params: dict[str, Any] | None = None) -> JSONValue:
        """Record the call and return the canned body."""
        self.calls.append((endpoint, params))
        return self.body


@pytest.fixture
def client(cfbd_fixture: Callable[[str], JSONValue]) -> FakeClient:
    """Return a fake client serving the example player stats."""
    return FakeClient(cfbd_fixture("stats_player_season_example"))


@pytest.fixture(autouse=True)
def roster_2025() -> None:
    """Seed definitions and 2025 roster rows for three of the fixture's players."""
    seed_stat_definitions()
    home = TeamFactory.create(
        cfbd_id=101, school="Home State", alternate_names=["Home St"]
    )
    coastal = TeamFactory.create(cfbd_id=102, school="Coastal Tech")
    home_season = TeamSeasonFactory.create(team=home, season__year=2025)
    coastal_season = TeamSeasonFactory.create(team=coastal, season_id=2025)
    for cfbd_id, team_season in [
        ("4000001", home_season),
        ("4000002", home_season),
        ("4000003", coastal_season),
    ]:
        PlayerSeasonFactory.create(
            player=PlayerFactory.create(cfbd_id=cfbd_id), team_season=team_season
        )


def _run(client: FakeClient, season: int = 2025, week: int | None = None) -> int:
    """Run the sync and return the rows it reports as written."""
    context = SyncContext(
        run=SyncRunFactory.create(season=season),
        client=client,  # ty: ignore[invalid-argument-type]  # test double for CfbdClient
        season=season,
        week=week,
    )
    return sync_player_season_stats(context).rows_upserted


def _value(cfbd_id: str, key: str) -> float:
    """Return the stored 2025 value of ``key`` for the player ``cfbd_id``."""
    return PlayerSeasonStat.objects.get(
        player_season__player__cfbd_id=cfbd_id,
        player_season__season_id=2025,
        stat_definition__key=key,
    ).value


def test_registered_after_players() -> None:
    """The sync is a registered resource that runs after ``players``."""
    spec = registry.get(PLAYER_SEASON_STATS)
    assert spec.sync is sync_player_season_stats
    assert spec.depends_on == (PLAYERS,)


def test_parse_skips_unusable_rows_and_reads_separators() -> None:
    """Bad rows are dropped and "1,204" and bare numbers both parse."""
    body: JSONValue = [
        {
            "playerId": "1",
            "team": "A",
            "category": "passing",
            "statType": "YDS",
            "stat": "1,204",
        },
        {
            "playerId": 2,
            "team": "A",
            "category": "passing",
            "statType": "ATT",
            "stat": 10,
        },
        {
            "playerId": "3",
            "team": "A",
            "category": "passing",
            "statType": "TD",
            "stat": "n/a",
        },
        {
            "playerId": "4",
            "team": "A",
            "category": "passing",
            "statType": "INT",
            "stat": True,
        },
        {"team": "A", "category": "passing", "statType": "INT", "stat": "1"},
        "junk",
    ]
    records = parse_player_stats(body)
    assert [(r.player_id, r.field, r.value) for r in records] == [
        ("1", "passing/YDS", 1204.0),
        ("2", "passing/ATT", 10.0),
    ]
    assert parse_player_stats({"not": "a list"}) == []


def test_one_call_per_season(client: FakeClient) -> None:
    """A season is one season-wide request, not one per team."""
    _run(client)
    assert client.calls == [("stats/player/season", {"year": 2025})]


def test_first_sync_stores_stats_per_player_season(client: FakeClient) -> None:
    """Values land on the right player season, matching alternate team names."""
    written = _run(client)
    assert written == PlayerSeasonStat.objects.count() == 10
    assert _value("4000001", "player.passing_yards") == 3204
    assert _value("4000001", "player.passing_attempts") == 412  # qualifier input
    assert _value("4000001", "player.rushing_carries") == 41  # qualifier input
    assert _value("4000002", "player.receiving_receptions") == 58  # "Home St"
    assert _value("4000003", "player.sacks") == 6.5


def test_unknown_field_null_and_rosterless_rows_are_not_stored(
    client: FakeClient, caplog: pytest.LogCaptureFixture
) -> None:
    """No definition, a null value, an unrostered team or player stores nothing."""
    with caplog.at_level(logging.WARNING):
        _run(client)
    assert not PlayerSeasonStat.objects.filter(
        player_season__player__cfbd_id__in=["9999999"]
    ).exists()
    assert not PlayerSeasonStat.objects.filter(
        player_season__player__cfbd_id="4000003",
        stat_definition__key="player.passes_defended",
    ).exists()
    assert not PlayerSeasonStat.objects.filter(
        player_season__player__cfbd_id="4000001", value=20
    ).exists()  # the Valley A&M row: no roster row on that team
    assert "defensive/BOGUS" in caplog.text
    assert "skipped 2 stats" in caplog.text


def test_resync_writes_nothing(client: FakeClient) -> None:
    """Running the same sync again changes no rows."""
    _run(client)
    assert _run(client) == 0


def test_changed_value_is_updated_in_place(client: FakeClient) -> None:
    """A later run overwrites a stat's value rather than adding a row."""
    _run(client)
    assert isinstance(client.body, list)
    for row in client.body:
        if isinstance(row, dict) and row.get("statType") == "COMPLETIONS":
            row["stat"] = "280"
    assert _run(client) == 1
    assert _value("4000001", "player.passing_completions") == 280
    assert PlayerSeasonStat.objects.count() == 10


def test_week_run_makes_the_same_single_call(client: FakeClient) -> None:
    """Season-to-date figures cost one call whatever the week."""
    _run(client, week=4)
    assert len(client.calls) == 1


def test_no_roster_stops_without_calling_cfbd(client: FakeClient) -> None:
    """With no players stored for the season, nothing is requested."""
    assert _run(client, season=2024) == 0
    assert client.calls == []


def test_empty_response_writes_nothing(client: FakeClient) -> None:
    """An empty list is logged and stores nothing."""
    client.body = []
    assert _run(client) == 0


def test_off_switch_makes_no_call_and_keeps_stored_stats(
    client: FakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Off, the sync makes no call; stats stored while it was on stay in place."""
    _run(client)
    stored = PlayerSeasonStat.objects.count()
    assert stored > 0
    client.calls.clear()
    monkeypatch.setenv("FEATURE_PLAYER_STATS", "false")
    assert _run(client) == 0
    assert client.calls == []
    assert PlayerSeasonStat.objects.count() == stored
