"""Tests for the game-level team and player stats sync."""

import copy
import json
from collections.abc import Callable
from typing import Any, override

import pytest

from core.tests.support.cfbd_fixtures import JSONValue
from stats.models import (
    Game,
    Player,
    PlayerGameStat,
    PlayerSeason,
    StatDefinition,
    TeamGameStat,
)
from stats.services.cfbd_errors import CfbdNoContentError, CfbdRequestError
from stats.services.game_stat_sources import (
    IGNORED_PLAYER_GAME_TYPES,
    IGNORED_TEAM_GAME_FIELDS,
    PLAYER_GAME_STATS,
    TEAM_GAME_STATS,
    target_keys,
)
from stats.services.seed_stat_definitions import seed_stat_definitions
from stats.services.sync_game_stats import (
    GAME_STATS,
    parse_values,
    sync_game_stats,
)
from stats.services.sync_registry import GAMES, PLAYERS, TEAMS, SyncContext, registry
from stats.services.sync_units import PartialSyncError
from stats.tests.factories import (
    GameFactory,
    PlayerFactory,
    PlayerSeasonFactory,
    SyncRunFactory,
    TeamFactory,
    TeamSeasonFactory,
)

pytestmark = pytest.mark.django_db


class FakeClient:
    """Answers CFBD requests from canned bodies and records the calls."""

    def __init__(self, teams: JSONValue, players: JSONValue) -> None:
        """Remember the bodies to return for each endpoint."""
        self.bodies = {"/games/teams": teams, "/games/players": players}
        self.calls: list[tuple[str, dict[str, Any] | None]] = []

    def get(self, endpoint: str, params: dict[str, Any] | None = None) -> JSONValue:
        """Record the call and return the canned body."""
        self.calls.append((endpoint, params))
        return self.bodies[endpoint]


@pytest.fixture
def client(cfbd_fixture: Callable[[str], JSONValue]) -> FakeClient:
    """Return a fake client serving the example box scores."""
    return FakeClient(
        cfbd_fixture("games_teams_example"), cfbd_fixture("games_players_example")
    )


@pytest.fixture
def game() -> Game:
    """Create the completed 2025 week 1 game the fixtures describe."""
    seed_stat_definitions()
    home = TeamSeasonFactory.create(
        team=TeamFactory.create(cfbd_id=1001, school="Home State"), season__year=2025
    )
    away = TeamSeasonFactory.create(
        team=TeamFactory.create(cfbd_id=1002, school="Away Tech"), season_id=2025
    )
    return GameFactory.create(
        cfbd_id=401752677,
        season_id=2025,
        home_team_season=home,
        away_team_season=away,
        completed=True,
    )


def _run(client: FakeClient, week: int | None = None) -> int:
    """Run the sync for 2025 and return the rows it reports as written."""
    context = SyncContext(
        run=SyncRunFactory.create(season=2025),
        client=client,  # ty: ignore[invalid-argument-type]  # test double for CfbdClient
        season=2025,
        week=week,
    )
    return sync_game_stats(context).rows_upserted


def _team(game: Game, side: str, key: str) -> float:
    """Return the stored team value for ``key`` on the home or away side."""
    team_season = getattr(game, f"{side}_team_season")
    return TeamGameStat.objects.get(
        game=game, team_season=team_season, stat_definition__key=key
    ).value


def test_registered_after_its_inputs() -> None:
    """The sync registers as ``game_stats`` after teams, games and players."""
    spec = registry.get(GAME_STATS)
    assert spec.sync is sync_game_stats
    assert set(spec.depends_on) == {TEAMS, GAMES, PLAYERS}


def test_every_mapped_key_has_a_definition() -> None:
    """Each key the maps feed is a live, synced definition in the seed file."""
    seed_stat_definitions()
    live = set(
        StatDefinition.objects.filter(is_derived=False, deprecated=False).values_list(
            "key", flat=True
        )
    )
    mapped = {
        key
        for target in [*TEAM_GAME_STATS.values(), *PLAYER_GAME_STATS.values()]
        for key in target_keys(target)
    }
    assert mapped <= live


@pytest.mark.parametrize(
    ("raw", "target", "expected"),
    [
        ("412", "team.total_yards", [("team.total_yards", 412.0)]),
        ("-5", "team.passing_yards", [("team.passing_yards", -5.0)]),
        (7, "team.passing_yards", [("team.passing_yards", 7.0)]),
        ("31:22", "team.possession_time", [("team.possession_time", 1882.0)]),
        ("20-30", ("a", "b"), [("a", 20.0), ("b", 30.0)]),
        ("3/4", ("a", "b"), [("a", 3.0), ("b", 4.0)]),
        ("--", "team.total_yards", []),
        ("--", ("a", "b"), []),
        ("12", ("a", "b"), []),
        ("nan", "team.total_yards", []),
        ("inf", "team.total_yards", []),
        (None, "team.total_yards", []),
        (True, "team.total_yards", []),
    ],
)
def test_parse_values(
    raw: JSONValue, target: str | tuple[str, str], expected: list[tuple[str, float]]
) -> None:
    """Numbers, clocks and pairs parse; anything else yields nothing."""
    assert parse_values(raw, target) == expected


def test_stores_team_and_player_game_stats(game: Game, client: FakeClient) -> None:
    """Both sides' box scores are stored, with pairs and clocks split out."""
    assert _run(client) > 0
    assert _team(game, "home", "team.total_yards") == 412
    assert _team(game, "home", "team.pass_completions") == 20
    assert _team(game, "home", "team.pass_attempts") == 30
    assert _team(game, "home", "team.third_down_conversions") == 6
    assert _team(game, "home", "team.penalty_yards") == 45
    assert _team(game, "home", "team.possession_time") == 1882
    assert _team(game, "away", "team.passing_yards") == -5
    assert _team(game, "away", "team.turnovers_lost") == 3
    # Unmapped and unusable fields are not stored.
    assert not TeamGameStat.objects.filter(
        stat_definition__key__contains="fourth"
    ).exists()
    passing = PlayerGameStat.objects.get(
        game=game,
        player_season__player__cfbd_id="5001",
        stat_definition__key="player.passing_yards",
    )
    assert passing.value == 250
    assert PlayerGameStat.objects.filter(
        player_season__player__cfbd_id="6001",
        player_season__team_season=game.away_team_season,
        stat_definition__key="player.field_goals_attempted",
        value=2,
    ).exists()


def test_player_not_on_roster_is_created(game: Game, client: FakeClient) -> None:
    """A player the roster lacks gets a Player and PlayerSeason from the box score."""
    _run(client)
    player = Player.objects.get(cfbd_id="5003")
    assert player.name == "Walk On"
    season = PlayerSeason.objects.get(player=player)
    assert season.team_season == game.home_team_season
    assert season.position == ""


def test_rostered_player_is_reused(game: Game, client: FakeClient) -> None:
    """A player already on the roster keeps their PlayerSeason."""
    player = PlayerFactory.create(cfbd_id="5001", name="Quinn Back")
    roster = PlayerSeasonFactory.create(
        player=player, team_season=game.home_team_season, position="QB"
    )
    _run(client)
    assert PlayerSeason.objects.filter(player=player).count() == 1
    assert PlayerGameStat.objects.filter(player_season=roster).exists()


def test_resync_is_idempotent(game: Game, client: FakeClient) -> None:
    """A second run against unchanged data writes nothing."""
    _run(client, week=1)
    before = list(TeamGameStat.objects.order_by("pk").values_list("pk", "value"))
    assert _run(client, week=1) == 0
    assert (
        list(TeamGameStat.objects.order_by("pk").values_list("pk", "value")) == before
    )


def test_resync_applies_corrections_and_removes_dropped_rows(
    game: Game, client: FakeClient
) -> None:
    """A corrected value is updated and a field CFBD dropped is deleted."""
    _run(client, week=1)
    body = client.bodies["/games/teams"]
    assert isinstance(body, list)
    home = json.loads(json.dumps(body))
    stats = home[0]["teams"][0]["stats"]
    stats[0]["stat"] = "420"
    home[0]["teams"][0]["stats"] = [s for s in stats if s["category"] != "turnovers"]
    client.bodies["/games/teams"] = home

    assert _run(client, week=1) == 2
    assert _team(game, "home", "team.total_yards") == 420
    assert not TeamGameStat.objects.filter(
        game=game,
        team_season=game.home_team_season,
        stat_definition__key="team.turnovers_lost",
    ).exists()


def test_week_run_makes_two_calls_per_week(game: Game, client: FakeClient) -> None:
    """A week run asks for that week from both endpoints, with its season type."""
    _run(client, week=1)
    assert client.calls == [
        ("/games/teams", {"year": 2025, "week": 1, "seasonType": "regular"}),
        ("/games/players", {"year": 2025, "week": 1, "seasonType": "regular"}),
    ]


def test_season_run_fetches_only_weeks_without_stats(
    game: Game, client: FakeClient
) -> None:
    """A season run skips weeks whose completed games already have stats."""
    GameFactory.create(season_id=2025, week=2, completed=False)
    _run(client)
    assert len(client.calls) == 2
    client.calls.clear()
    _run(client)
    assert client.calls == []


def test_season_run_backfills_a_new_week(game: Game, client: FakeClient) -> None:
    """A newly completed week is the only one requested on the next season run."""
    _run(client)
    client.calls.clear()
    GameFactory.create(season_id=2025, week=2, completed=True)
    _run(client)
    assert [params["week"] for _, params in client.calls if params is not None] == [
        2,
        2,
    ]


def test_games_not_stored_are_skipped(
    game: Game, client: FakeClient, caplog: pytest.LogCaptureFixture
) -> None:
    """A game id the games sync has not stored is skipped and logged."""
    with caplog.at_level("WARNING"):
        _run(client)
    assert "1 games are not stored" in caplog.text


def test_ignored_fields_are_not_logged(
    game: Game, client: FakeClient, caplog: pytest.LogCaptureFixture
) -> None:
    """Averages and QBR, left out on purpose, raise no unmapped warning."""
    with caplog.at_level("WARNING"):
        _run(client)
    assert "yardsPerPass" not in caplog.text
    assert "passing/QBR" not in caplog.text
    assert "no StatDefinition mapping" not in caplog.text


def test_new_fields_are_logged_once(
    game: Game, client: FakeClient, caplog: pytest.LogCaptureFixture
) -> None:
    """A field CFBD adds that nobody mapped is named in one warning per endpoint."""
    teams: Any = copy.deepcopy(client.bodies["/games/teams"])
    players: Any = copy.deepcopy(client.bodies["/games/players"])
    for item in teams:
        for entry in item["teams"]:
            entry["stats"].append({"category": "newTeamField", "stat": "3"})
    for item in players:
        for entry in item["teams"]:
            entry["categories"].append(
                {"name": "blocking", "types": [{"name": "PAN", "athletes": []}]}
            )
    with caplog.at_level("WARNING"):
        _run(FakeClient(teams, players))
    assert caplog.text.count("newTeamField") == 1
    assert caplog.text.count("blocking/PAN") == 1
    assert "yardsPerPass" not in caplog.text


def test_ignored_and_mapped_fields_are_disjoint() -> None:
    """A field is either stored or ignored, never both."""
    assert not set(TEAM_GAME_STATS) & IGNORED_TEAM_GAME_FIELDS
    assert not {t for _, t in PLAYER_GAME_STATS if t in IGNORED_PLAYER_GAME_TYPES}


def test_defensive_and_return_stats_are_stored(game: Game) -> None:
    """Team defensive counts and player return longs reach their definitions."""
    teams: JSONValue = [
        {
            "id": 401752677,
            "teams": [
                {
                    "teamId": 1001,
                    "homeAway": "home",
                    "stats": [
                        {"category": "defensiveTDs", "stat": "1"},
                        {"category": "interceptionTDs", "stat": "1"},
                        {"category": "interceptionYards", "stat": "37"},
                        {"category": "qbHurries", "stat": "4"},
                        {"category": "tackles", "stat": "55"},
                        {"category": "totalFumbles", "stat": "2"},
                    ],
                }
            ],
        }
    ]
    players: JSONValue = [
        {
            "id": 401752677,
            "teams": [
                {
                    "homeAway": "home",
                    "categories": [
                        {
                            "name": "kickReturns",
                            "types": [
                                {
                                    "name": "LONG",
                                    "athletes": [
                                        {"id": "5004", "name": "Kay Ar", "stat": "41"}
                                    ],
                                }
                            ],
                        },
                        {
                            "name": "puntReturns",
                            "types": [
                                {
                                    "name": "LONG",
                                    "athletes": [
                                        {"id": "5004", "name": "Kay Ar", "stat": "12"}
                                    ],
                                }
                            ],
                        },
                    ],
                }
            ],
        }
    ]
    _run(FakeClient(teams, players))
    assert _team(game, "home", "team.defensive_tds") == 1
    assert _team(game, "home", "team.interception_tds") == 1
    assert _team(game, "home", "team.interception_return_yards") == 37
    assert _team(game, "home", "team.qb_hurries") == 4
    assert _team(game, "home", "team.tackles") == 55
    assert _team(game, "home", "team.fumbles") == 2
    longs = dict(
        PlayerGameStat.objects.filter(game=game).values_list(
            "stat_definition__key", "value"
        )
    )
    assert longs == {"player.kick_return_long": 41, "player.punt_return_long": 12}


def test_nothing_to_do_without_completed_games(client: FakeClient) -> None:
    """With no completed games the sync makes no calls."""
    seed_stat_definitions()
    GameFactory.create(season__year=2025, completed=False)
    assert _run(client) == 0
    assert client.calls == []


def test_reports_weeks_touched(game: Game, client: FakeClient) -> None:
    """The result names the weeks whose rows changed."""
    context = SyncContext(
        run=SyncRunFactory.create(season=2025),
        client=client,  # ty: ignore[invalid-argument-type]  # test double for CfbdClient
        season=2025,
        week=1,
    )
    assert sync_game_stats(context).weeks == frozenset({1})
    assert sync_game_stats(context).weeks == frozenset()


class WeekFailingClient(FakeClient):
    """Rejects the team endpoint with an HTTP 400 while ``broken`` is set."""

    broken = True

    @override
    def get(self, endpoint: str, params: dict[str, Any] | None = None) -> JSONValue:
        """Raise for the team endpoint while broken, else answer normally."""
        if self.broken and endpoint == "/games/teams":
            raise CfbdRequestError("HTTP 400", status_code=400)
        return super().get(endpoint, params)


def test_a_failed_week_is_recorded_and_a_resume_skips_finished_weeks(
    game: Game, client: FakeClient
) -> None:
    """A week CFBD rejects fails the resource; the resume repeats only that week."""
    run = SyncRunFactory.create(season=2025)
    flaky = WeekFailingClient(
        client.bodies["/games/teams"], client.bodies["/games/players"]
    )
    context = SyncContext(
        run=run,
        client=flaky,  # ty: ignore[invalid-argument-type]  # test double for CfbdClient
        season=2025,
        week=None,
    )
    with pytest.raises(PartialSyncError, match="1 of 1 units failed"):
        sync_game_stats(context)
    run.refresh_from_db()
    assert run.failed_units == {GAME_STATS: {"regular:1": "HTTP 400"}}
    assert not TeamGameStat.objects.exists()
    flaky.broken = False
    resumed = SyncRunFactory.create(season=2025, resumed_from=run)
    again = SyncContext(
        run=resumed,
        client=flaky,  # ty: ignore[invalid-argument-type]  # test double for CfbdClient
        season=2025,
        week=None,
    )
    assert sync_game_stats(again).rows_upserted > 0
    resumed.refresh_from_db()
    assert resumed.completed_units == {GAME_STATS: ["regular:1"]}
    # With the week marked done, a third run makes no requests at all.
    flaky.calls.clear()
    third = SyncContext(
        run=resumed,
        client=flaky,  # ty: ignore[invalid-argument-type]  # test double for CfbdClient
        season=2025,
        week=1,
    )
    sync_game_stats(third)
    assert flaky.calls == []


def test_a_week_cfbd_has_no_data_for_is_done_not_failed(
    game: Game, client: FakeClient
) -> None:
    """An HTTP 204 for a week stores nothing and does not fail the resource."""

    class NoContentClient(FakeClient):
        """Answers every request with HTTP 204."""

        @override
        def get(self, endpoint: str, params: dict[str, Any] | None = None) -> JSONValue:
            """Raise the no-content error."""
            raise CfbdNoContentError("HTTP 204")

    run = SyncRunFactory.create(season=2025)
    context = SyncContext(
        run=run,
        client=NoContentClient({}, {}),  # ty: ignore[invalid-argument-type]  # test double for CfbdClient
        season=2025,
        week=None,
    )
    assert sync_game_stats(context).rows_upserted == 0
    run.refresh_from_db()
    assert run.failed_units == {}
    assert run.completed_units == {GAME_STATS: ["regular:1"]}


def test_off_switch_fetches_only_team_stats(
    game: Game, client: FakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Off, a week costs one call, and no player, roster or game rows are written."""
    monkeypatch.setenv("FEATURE_PLAYER_STATS", "false")
    assert _run(client, week=1) > 0
    assert client.calls == [
        ("/games/teams", {"year": 2025, "week": 1, "seasonType": "regular"})
    ]
    assert TeamGameStat.objects.exists()
    assert not PlayerGameStat.objects.exists()
    assert not Player.objects.exists()
    assert not PlayerSeason.objects.exists()


def test_off_switch_keeps_player_rows_stored_while_on(
    game: Game, client: FakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A later run with player stats off leaves the earlier player rows alone."""
    _run(client, week=1)
    stored = PlayerGameStat.objects.count()
    assert stored > 0
    monkeypatch.setenv("FEATURE_PLAYER_STATS", "false")
    _run(client, week=1)
    assert PlayerGameStat.objects.count() == stored
