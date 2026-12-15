"""Tests for the players and season rosters sync."""

from collections.abc import Callable
from typing import Any

import pytest

from core.tests.support.cfbd_fixtures import JSONValue
from stats.models import Player, PlayerSeason
from stats.services.sync_players import parse_roster, sync_players
from stats.services.sync_registry import PLAYERS, TEAMS, SyncContext, registry
from stats.tests.factories import (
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
    """Return a fake client serving the example roster."""
    return FakeClient(cfbd_fixture("roster_example"))


@pytest.fixture(autouse=True)
def teams_2025() -> None:
    """Create the 2025 memberships the roster fixture refers to."""
    home = TeamFactory.create(
        cfbd_id=101, school="Home State", alternate_names=["Home St"]
    )
    coastal = TeamFactory.create(cfbd_id=102, school="Coastal Tech")
    TeamSeasonFactory.create(team=home, season__year=2025)
    TeamSeasonFactory.create(team=coastal, season_id=2025)


def _run(client: FakeClient, season: int = 2025, week: int | None = None) -> int:
    """Run the sync and return the rows it reports as written."""
    context = SyncContext(
        run=SyncRunFactory.create(season=season),
        client=client,  # ty: ignore[invalid-argument-type]  # test double for CfbdClient
        season=season,
        week=week,
    )
    return sync_players(context).rows_upserted


def test_registered_after_teams() -> None:
    """The sync registers as ``players`` and depends on ``teams``."""
    spec = registry.get(PLAYERS)
    assert spec.sync is sync_players
    assert spec.depends_on == (TEAMS,)


def test_one_call_per_season(client: FakeClient) -> None:
    """A season is one season-wide request, not one per team."""
    _run(client)
    assert client.calls == [("/roster", {"year": 2025})]


def test_first_sync_stores_players_and_rosters(client: FakeClient) -> None:
    """Players and roster rows are created; unknown teams and id-less rows skipped."""
    written = _run(client)
    assert Player.objects.count() == 3  # Kai Moss (unknown team) is skipped
    assert PlayerSeason.objects.count() == 4
    assert written == 3 + 4
    rivers = PlayerSeason.objects.get(
        player__cfbd_id="4000001", team_season__team__cfbd_id=101
    )
    assert (rivers.position, rivers.jersey, rivers.class_year) == ("QB", 7, 3)
    assert rivers.player.name == "Sam Rivers"


def test_team_resolved_by_alternate_name(client: FakeClient) -> None:
    """A roster row naming the team by an alternate name still resolves."""
    _run(client)
    park = PlayerSeason.objects.get(player__cfbd_id="4000002")
    assert park.team_season.team.school == "Home State"


def test_missing_fields_become_blank_or_null(client: FakeClient) -> None:
    """A null position, jersey and class year are stored as blank and null."""
    _run(client)
    stone = PlayerSeason.objects.get(player__cfbd_id="4000003")
    assert (stone.position, stone.jersey, stone.class_year) == ("", None, None)


def test_transfer_adds_a_row_and_keeps_the_old_one(client: FakeClient) -> None:
    """The same player on two teams has two PlayerSeason rows."""
    _run(client)
    rows = PlayerSeason.objects.filter(player__cfbd_id="4000001")
    assert sorted(r.team_season.team.cfbd_id for r in rows) == [101, 102]
    assert Player.objects.filter(cfbd_id="4000001").count() == 1


def test_later_roster_without_old_row_keeps_it(client: FakeClient) -> None:
    """A re-sync that no longer lists a team's row does not delete it."""
    _run(client)
    assert isinstance(client.body, list)
    client.body = [
        row
        for row in client.body
        if not (isinstance(row, dict) and row.get("team") == "Home State")
    ]
    _run(client)
    assert PlayerSeason.objects.filter(team_season__team__cfbd_id=101).count() == 2


def test_resync_writes_nothing(client: FakeClient) -> None:
    """Running the same sync again changes no rows."""
    _run(client)
    assert _run(client) == 0


def test_changed_jersey_is_updated(client: FakeClient) -> None:
    """A changed jersey number updates the existing row."""
    _run(client)
    assert isinstance(client.body, list)
    first = client.body[0]
    assert isinstance(first, dict)
    client.body = [{**first, "jersey": 12}, *client.body[1:]]
    assert _run(client) == 1
    assert (
        PlayerSeason.objects.get(
            player__cfbd_id="4000001", team_season__team__cfbd_id=101
        ).jersey
        == 12
    )


def test_roster_matches_only_the_synced_season(client: FakeClient) -> None:
    """A team with no membership in the season is not matched via another season."""
    TeamSeasonFactory.create(
        team=TeamFactory.create(school="Nowhere College"), season__year=2024
    )
    _run(client)
    assert not PlayerSeason.objects.filter(player__cfbd_id="4000004").exists()


def test_week_run_skips_when_season_is_synced(client: FakeClient) -> None:
    """A weekly run makes no CFBD calls once the season's rosters exist."""
    _run(client)
    client.calls.clear()
    assert _run(client, week=3) == 0
    assert client.calls == []


def test_week_run_syncs_when_season_is_empty(client: FakeClient) -> None:
    """A weekly run on an empty season still loads the rosters."""
    assert _run(client, week=1) > 0


def test_empty_response_writes_nothing(client: FakeClient) -> None:
    """An empty roster body stores nothing."""
    client.body = []
    assert _run(client) == 0
    assert Player.objects.count() == 0


def test_parse_roster_skips_malformed_rows() -> None:
    """Rows without id, name or team are dropped; a non-list body gives nothing."""
    assert parse_roster({"oops": 1}) == []
    assert parse_roster([5, {"id": "1", "firstName": "A"}, {"id": True}]) == []
    rows = parse_roster(
        [
            {
                "id": 9,
                "firstName": "A",
                "lastName": "B",
                "team": "T",
                "jersey": -1,
                "year": True,
            }
        ]
    )
    assert [(r.cfbd_id, r.name, r.jersey, r.class_year) for r in rows] == [
        ("9", "A B", None, None)
    ]


@pytest.mark.parametrize(
    ("year", "expected"),
    [(1, 1), (4, 4), (0, None), (2025, None), (5, None), (-1, None), (None, None)],
)
def test_parse_roster_keeps_only_real_class_years(
    year: int | None, expected: int | None
) -> None:
    """Real CFBD rows send ``0`` and the season year (2025) as a class year.

    Regression for E5-20: the recorded 2025 ``/roster`` had both placeholders,
    and they were stored as the player's class year.
    """
    rows = parse_roster(
        [{"id": "1", "firstName": "A", "lastName": "B", "team": "T", "year": year}]
    )
    assert rows[0].class_year == expected


def test_off_switch_makes_no_call_and_stores_nothing(
    client: FakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With player stats off the roster sync neither calls CFBD nor writes rows."""
    monkeypatch.setenv("FEATURE_PLAYER_STATS", "false")
    assert _run(client) == 0
    assert client.calls == []
    assert not Player.objects.exists()
    assert not PlayerSeason.objects.exists()
