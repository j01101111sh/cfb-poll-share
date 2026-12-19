"""Tests for the per-game efficiency sync (#578)."""

from collections.abc import Callable
from datetime import timedelta
from typing import Any, override

import pytest
import time_machine
from django.core.cache import caches
from django.utils import timezone

from core.tests.factories import SiteSettingFactory
from core.tests.support.cfbd_fixtures import JSONValue
from stats.models import ApiCallLog, Classification, Game, Season, TeamGameStat
from stats.services.cfbd_errors import (
    CfbdNoContentError,
    CfbdQuotaExhaustedError,
    CfbdRequestError,
)
from stats.services.game_efficiency import EFFICIENCY_KEYS
from stats.services.seed_stat_definitions import seed_stat_definitions
from stats.services.sync_game_advanced import (
    CALL_PAUSE_SECONDS,
    GAME_ADVANCED,
    _Pacer,
    estimate_calls,
    sync_game_advanced,
)
from stats.services.sync_game_stats import GAME_STATS
from stats.services.sync_registry import GAMES, TEAMS, SyncContext, registry
from stats.services.sync_units import PartialSyncError, UnitProgress
from stats.tests.factories import (
    ApiCallLogFactory,
    GameFactory,
    SeasonFactory,
    StatDefinitionFactory,
    SyncRunFactory,
    TeamFactory,
    TeamGameStatFactory,
    TeamSeasonFactory,
)

pytestmark = pytest.mark.django_db

# Pauses the sync asked for, instead of sleeping them.
SLEPT: list[float] = []


@pytest.fixture(autouse=True)
def _no_sleeping() -> None:
    """Forget the pauses of an earlier test."""
    SLEPT.clear()


class FakeClient:
    """Answers every advanced box score request with one canned body."""

    def __init__(self, body: JSONValue) -> None:
        """Remember the body to return."""
        self.body = body
        self.calls: list[tuple[str, dict[str, Any] | None]] = []

    def get(self, endpoint: str, params: dict[str, Any] | None = None) -> JSONValue:
        """Record the call and return the canned body."""
        self.calls.append((endpoint, params))
        return self.body


def _setting(key: str, value: str) -> None:
    """Save a site setting and drop the cached copy."""
    SiteSettingFactory.create(key=key, value=value)
    caches["default"].clear()


@pytest.fixture
def client(cfbd_fixture: Callable[[str], JSONValue]) -> FakeClient:
    """Return a fake client serving the example advanced box score."""
    return FakeClient(cfbd_fixture("game_box_advanced_example"))


@pytest.fixture
def game() -> Game:
    """Create the completed FBS-versus-FBS 2025 game the fixture describes."""
    seed_stat_definitions()
    return _game(1001, "Home State", "Away Tech")


def _game(
    cfbd_id: int,
    home_school: str,
    away_school: str,
    *,
    away_class: str = Classification.FBS,
    week: int = 1,
) -> Game:
    """Create a completed 2025 game between two named schools."""
    if not Season.objects.filter(year=2025).exists():
        SeasonFactory.create(year=2025)
    home = TeamSeasonFactory.create(
        team=TeamFactory.create(school=home_school),
        season_id=2025,
        classification=Classification.FBS,
    )
    away = TeamSeasonFactory.create(
        team=TeamFactory.create(school=away_school),
        season_id=2025,
        classification=away_class,
    )
    return GameFactory.create(
        cfbd_id=cfbd_id,
        season_id=2025,
        week=week,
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
    return sync_game_advanced(context, sleep=SLEPT.append).rows_upserted


def _value(game: Game, side: str, key: str) -> float:
    """Return the stored value of ``key`` for the home or away side."""
    return TeamGameStat.objects.get(
        game=game,
        team_season=getattr(game, f"{side}_team_season"),
        stat_definition__key=key,
    ).value


def test_registered_after_its_inputs() -> None:
    """The sync registers after teams, games and game stats, costing no counted calls."""
    spec = registry.get(GAME_ADVANCED)
    assert spec.sync is sync_game_advanced
    assert set(spec.depends_on) == {TEAMS, GAMES, GAME_STATS}
    assert (spec.season_calls, spec.week_calls) == (0, 0)


def test_off_by_default_makes_no_calls(game: Game, client: FakeClient) -> None:
    """With the feature off nothing is requested or stored."""
    assert _run(client) == 0
    assert client.calls == []
    assert not TeamGameStat.objects.exists()


def test_stores_counts_for_both_teams(game: Game, client: FakeClient) -> None:
    """One call per game stores each team's offense and defense counts."""
    _setting("FEATURE_GAME_EFFICIENCY", "true")
    assert _run(client) > 0
    assert client.calls == [("/game/box/advanced", {"id": 1001})]
    assert _value(game, "home", "team.off_plays") == 55
    assert _value(game, "home", "team.def_plays") == 41
    assert _value(game, "away", "team.off_plays") == 41
    assert _value(game, "away", "team.off_successful_plays") == 16
    assert _value(game, "home", "team.def_successful_plays") == 16


def test_a_rerun_costs_nothing(game: Game, client: FakeClient) -> None:
    """A game that already has its counts is not requested again."""
    _setting("FEATURE_GAME_EFFICIENCY", "true")
    _run(client)
    client.calls.clear()
    assert _run(client) == 0
    assert client.calls == []


def test_a_week_run_refetches_and_replaces(game: Game, client: FakeClient) -> None:
    """A run narrowed to a week requests its games again; changes flow through."""
    _setting("FEATURE_GAME_EFFICIENCY", "true")
    _run(client)
    stale = TeamGameStat.objects.get(
        game=game,
        team_season=game.home_team_season,
        stat_definition__key="team.off_plays",
    )
    stale.value = 1.0
    stale.save()
    assert _run(client, week=1) == 1
    assert _value(game, "home", "team.off_plays") == 55
    assert len(client.calls) == 2


def test_only_fbs_versus_fbs_games_are_requested(client: FakeClient) -> None:
    """A game with an FCS side is never requested."""
    seed_stat_definitions()
    _game(2001, "Home State", "Away Tech", away_class=Classification.FCS)
    _setting("FEATURE_GAME_EFFICIENCY", "true")
    assert _run(client) == 0
    assert client.calls == []


def test_the_call_cap_limits_a_run_oldest_first(client: FakeClient) -> None:
    """A run makes at most the configured number of calls."""
    seed_stat_definitions()
    first = _game(3001, "Home State", "Away Tech", week=1)
    _game(3002, "Home State", "Away Tech", week=2)
    _setting("FEATURE_GAME_EFFICIENCY", "true")
    _setting("GAME_EFFICIENCY_MAX_CALLS_PER_RUN", "1")
    _run(client)
    assert len(client.calls) == 1
    assert TeamGameStat.objects.filter(game=first).exists()


def test_a_body_that_names_other_teams_is_skipped(game: Game) -> None:
    """If the response does not name both teams nothing is stored."""
    _setting("FEATURE_GAME_EFFICIENCY", "true")
    body: JSONValue = {"teams": {"ppa": [{"team": "Someone Else", "plays": 50}]}}
    assert _run(FakeClient(body)) == 0
    assert not TeamGameStat.objects.exists()


def test_box_score_sync_keeps_efficiency_rows(game: Game, client: FakeClient) -> None:
    """Resyncing a week's box scores does not delete the efficiency counts."""
    from stats.services.sync_game_stats import _replace  # private helper under test

    _setting("FEATURE_GAME_EFFICIENCY", "true")
    _run(client)
    before = TeamGameStat.objects.filter(
        stat_definition__key__in=EFFICIENCY_KEYS
    ).count()
    yards = StatDefinitionFactory.create(key="team.test_yards")
    TeamGameStatFactory.create(game=game, stat_definition=yards)
    _replace(TeamGameStat, {game.pk}, [], "team_season")
    assert not TeamGameStat.objects.filter(stat_definition=yards).exists()
    assert (
        TeamGameStat.objects.filter(stat_definition__key__in=EFFICIENCY_KEYS).count()
        == before
    )


class ThrottledClient(FakeClient):
    """Refuses the first request with a quota error that clears after ``wait``."""

    def __init__(self, body: JSONValue, wait: timedelta) -> None:
        """Remember the body and how long the first refusal lasts."""
        super().__init__(body)
        self.wait = wait
        self.refused = False

    @override
    def get(self, endpoint: str, params: dict[str, Any] | None = None) -> JSONValue:
        """Refuse once, then answer as usual."""
        if not self.refused:
            self.refused = True
            raise CfbdQuotaExhaustedError(timezone.now() + self.wait)
        return super().get(endpoint, params)


def test_a_short_throttle_is_waited_out(
    game: Game, cfbd_fixture: Callable[[str], JSONValue]
) -> None:
    """A 429 with a short Retry-After pauses the run and then carries on."""
    _setting("FEATURE_GAME_EFFICIENCY", "true")
    client = ThrottledClient(
        cfbd_fixture("game_box_advanced_example"), timedelta(seconds=30)
    )
    assert _run(client) > 0
    assert SLEPT
    assert 20 < SLEPT[0] < 40
    assert _value(game, "home", "team.off_plays") == 55


def test_a_long_throttle_is_the_monthly_quota(
    game: Game, cfbd_fixture: Callable[[str], JSONValue]
) -> None:
    """A throttle past five minutes ends the run with the quota error."""
    _setting("FEATURE_GAME_EFFICIENCY", "true")
    client = ThrottledClient(
        cfbd_fixture("game_box_advanced_example"), timedelta(days=3)
    )
    with pytest.raises(CfbdQuotaExhaustedError):
        _run(client)
    assert SLEPT == []


def test_calls_are_paced(client: FakeClient) -> None:
    """The run pauses between games, not before the first."""
    seed_stat_definitions()
    _game(5001, "Home State", "Away Tech", week=1)
    _game(5002, "Home State", "Away Tech", week=2)
    _setting("FEATURE_GAME_EFFICIENCY", "true")
    _run(client)
    assert SLEPT == [CALL_PAUSE_SECONDS]


class LocalClient(FakeClient):
    """A source that reads local files, so it needs no pacing."""

    paces_calls = False


def test_a_local_source_is_not_paced(client: FakeClient) -> None:
    """Reading a snapshot or the archive never waits between games."""
    seed_stat_definitions()
    _game(5001, "Home State", "Away Tech", week=1)
    _game(5002, "Home State", "Away Tech", week=2)
    _setting("FEATURE_GAME_EFFICIENCY", "true")
    local = LocalClient(client.body)
    assert _run(local) > 0
    assert SLEPT == []
    assert len(local.calls) == 2


class NoContentClient:
    """Answers every request with CFBD's HTTP 204 and logs it as the client does."""

    def __init__(self) -> None:
        """Start with no calls."""
        self.calls: list[tuple[str, dict[str, Any] | None]] = []

    def get(self, endpoint: str, params: dict[str, Any] | None = None) -> JSONValue:
        """Record the call, write the 204 log row and raise like the client."""
        self.calls.append((endpoint, params))
        ApiCallLogFactory.create(
            endpoint=endpoint,
            params=params or {},
            status_code=204,
            outcome=ApiCallLog.Outcome.OK,
            requested_at=timezone.now(),
        )
        raise CfbdNoContentError("HTTP 204, no data", status_code=204)


def test_a_204_is_skipped_without_error(game: Game) -> None:
    """A game CFBD has no data for stores nothing and does not fail the run."""
    _setting("FEATURE_GAME_EFFICIENCY", "true")
    empty = NoContentClient()
    assert _run(empty) == 0  # ty: ignore[invalid-argument-type]  # test double
    assert len(empty.calls) == 1
    assert not TeamGameStat.objects.filter(
        stat_definition__key__in=EFFICIENCY_KEYS
    ).exists()


def test_a_204_game_waits_before_it_is_asked_again(game: Game) -> None:
    """A recent game is retried after a week; the next run does not ask again."""
    _setting("FEATURE_GAME_EFFICIENCY", "true")
    game.start_date = timezone.now() - timedelta(days=3)
    game.save()
    empty = NoContentClient()
    with time_machine.travel(timezone.now(), tick=False) as clock:
        _run(empty)  # ty: ignore[invalid-argument-type]  # test double
        _run(empty)  # ty: ignore[invalid-argument-type]  # test double
        assert len(empty.calls) == 1
        clock.shift(timedelta(days=8))
        _run(empty)  # ty: ignore[invalid-argument-type]  # test double
        assert len(empty.calls) == 2


def test_an_old_204_game_waits_longer(game: Game) -> None:
    """A game from months ago is not asked again after a week, only after 60 days."""
    _setting("FEATURE_GAME_EFFICIENCY", "true")
    game.start_date = timezone.now() - timedelta(days=120)
    game.save()
    empty = NoContentClient()
    with time_machine.travel(timezone.now(), tick=False) as clock:
        _run(empty)  # ty: ignore[invalid-argument-type]  # test double
        clock.shift(timedelta(days=8))
        _run(empty)  # ty: ignore[invalid-argument-type]  # test double
        assert len(empty.calls) == 1
        clock.shift(timedelta(days=60))
        _run(empty)  # ty: ignore[invalid-argument-type]  # test double
        assert len(empty.calls) == 2


def test_a_204_game_does_not_use_up_the_cap(client: FakeClient) -> None:
    """Games in their wait are left out before the per-run cap is applied."""
    seed_stat_definitions()
    first = _game(7001, "Home State", "Away Tech", week=1)
    _game(7002, "Home State", "Away Tech", week=2)
    _setting("FEATURE_GAME_EFFICIENCY", "true")
    _setting("GAME_EFFICIENCY_MAX_CALLS_PER_RUN", "1")
    ApiCallLogFactory.create(
        endpoint="/game/box/advanced",
        params={"id": first.cfbd_id},
        status_code=204,
        outcome=ApiCallLog.Outcome.OK,
        requested_at=timezone.now(),
    )
    _run(client)
    assert client.calls == [("/game/box/advanced", {"id": 7002})]


def test_estimate_is_zero_while_the_feature_is_off(game: Game) -> None:
    """Nothing is requested with the feature off, so nothing is priced."""
    assert estimate_calls(2025) == 0
    assert registry.calls_for(GAME_ADVANCED, 2025) == 0


def test_estimate_counts_eligible_games(client: FakeClient) -> None:
    """One call per FBS-versus-FBS game still lacking counts; FCS games are free."""
    seed_stat_definitions()
    _game(4001, "Home State", "Away Tech", week=1)
    _game(4002, "Home State", "Away Tech", week=2)
    _game(4003, "Home State", "Away Tech", away_class=Classification.FCS)
    _setting("FEATURE_GAME_EFFICIENCY", "true")
    assert estimate_calls(2025) == 2
    assert estimate_calls(2025, week=1) == 1
    _run(client)
    assert estimate_calls(2025) == 0


def test_estimate_is_capped_at_the_per_run_limit() -> None:
    """A season with more games than the cap is priced at the cap."""
    seed_stat_definitions()
    for index in range(3):
        _game(5000 + index, "Home State", "Away Tech", week=index + 1)
    _setting("FEATURE_GAME_EFFICIENCY", "true")
    _setting("GAME_EFFICIENCY_MAX_CALLS_PER_RUN", "2")
    assert estimate_calls(2025) == 2


def test_estimate_assumes_the_cap_for_a_season_not_loaded_yet() -> None:
    """With no games stored (a backfill loads them first) the cap is the bound."""
    _setting("FEATURE_GAME_EFFICIENCY", "true")
    assert estimate_calls(2019) == 60


class FailingClient(FakeClient):
    """Rejects the box score of the games named in ``bad`` with an HTTP 400."""

    def __init__(self, body: JSONValue, bad: set[int]) -> None:
        """Remember the body and the game ids CFBD refuses."""
        super().__init__(body)
        self.bad = bad

    @override
    def get(self, endpoint: str, params: dict[str, Any] | None = None) -> JSONValue:
        """Raise for a refused game, answer for the rest."""
        if params is not None and params["id"] in self.bad:
            self.calls.append((endpoint, params))
            raise CfbdRequestError("HTTP 400", status_code=400)
        return super().get(endpoint, params)


def test_a_refused_game_does_not_stop_the_others_and_a_resume_retries_it(
    game: Game, cfbd_fixture: Callable[[str], JSONValue]
) -> None:
    """One game CFBD rejects is recorded; the run fails after the rest are stored."""
    _setting("FEATURE_GAME_EFFICIENCY", "true")
    _game(1002, "Other Home", "Other Away", week=2)
    body = cfbd_fixture("game_box_advanced_example")
    run = SyncRunFactory.create(season=2025)
    flaky = FailingClient(body, {1001})
    context = SyncContext(
        run=run,
        client=flaky,  # ty: ignore[invalid-argument-type]  # test double for CfbdClient
        season=2025,
        week=None,
    )
    with pytest.raises(PartialSyncError, match="1 of 2 units failed"):
        sync_game_advanced(context, sleep=SLEPT.append)
    run.refresh_from_db()
    assert run.failed_units == {GAME_ADVANCED: {"1001": "HTTP 400"}}
    assert run.completed_units == {GAME_ADVANCED: ["1002"]}
    # The resuming run inherits the finished unit and asks only for 1001.
    resumed = SyncRunFactory.create(
        season=2025, completed_units=run.completed_units, resumed_from=run
    )
    healthy = FakeClient(body)
    again = SyncContext(
        run=resumed,
        client=healthy,  # ty: ignore[invalid-argument-type]  # test double for CfbdClient
        season=2025,
        week=None,
    )
    sync_game_advanced(again, sleep=SLEPT.append)
    assert healthy.calls == [("/game/box/advanced", {"id": 1001})]
    resumed.refresh_from_db()
    assert resumed.failed_units == {}
    assert UnitProgress(resumed).is_done(GAME_ADVANCED, "1001")


def _concurrent_games(count: int) -> list[int]:
    """Create ``count`` completed games, the first the one the fixture describes."""
    seed_stat_definitions()
    ids = [2000 + i for i in range(count)]
    _game(ids[0], "Home State", "Away Tech", week=1)
    for index, cfbd_id in enumerate(ids[1:], start=2):
        _game(cfbd_id, f"Home {index}", f"Away {index}", week=index)
    return ids


def _concurrent_run(client: FakeClient) -> SyncContext:
    """Run the sync for 2025 with three workers and return its context."""
    _setting("FEATURE_GAME_EFFICIENCY", "true")
    _setting("GAME_EFFICIENCY_CONCURRENCY", "3")
    context = SyncContext(
        run=SyncRunFactory.create(season=2025),
        client=client,  # ty: ignore[invalid-argument-type]  # test double for CfbdClient
        season=2025,
        week=None,
    )
    sync_game_advanced(context, sleep=SLEPT.append)
    return context


def test_concurrent_run_stores_what_a_serial_run_does(
    client: FakeClient,
) -> None:
    """Every game is requested once and recorded, and rows are written."""
    ids = _concurrent_games(5)
    context = _concurrent_run(client)
    assert sorted(p["id"] for _, p in client.calls if p is not None) == ids
    assert sorted(context.run.completed_units[GAME_ADVANCED]) == sorted(
        str(i) for i in ids
    )
    assert TeamGameStat.objects.filter(
        game__cfbd_id=ids[0], stat_definition__key__in=EFFICIENCY_KEYS
    ).exists()


def test_concurrency_never_beats_the_call_cap(client: FakeClient) -> None:
    """Games are picked before any worker starts, so the cap holds."""
    _concurrent_games(6)
    _setting("GAME_EFFICIENCY_MAX_CALLS_PER_RUN", "2")
    _concurrent_run(client)
    assert len(client.calls) == 2


def test_a_throttle_in_a_concurrent_run_is_waited_out(
    cfbd_fixture: Callable[[str], JSONValue],
) -> None:
    """A 429 on one worker is retried and every game still gets stored."""
    ids = _concurrent_games(3)
    client = ThrottledClient(
        cfbd_fixture("game_box_advanced_example"), timedelta(seconds=30)
    )
    context = _concurrent_run(client)
    assert any(20 < s < 40 for s in SLEPT)
    assert UnitProgress(context.run).failed(GAME_ADVANCED) == []
    assert len(context.run.completed_units[GAME_ADVANCED]) == len(ids)


def test_a_quota_failure_stops_a_concurrent_run(
    cfbd_fixture: Callable[[str], JSONValue],
) -> None:
    """A throttle past five minutes ends the run with the quota error."""
    _concurrent_games(5)
    client = ThrottledClient(
        cfbd_fixture("game_box_advanced_example"), timedelta(days=3)
    )
    with pytest.raises(CfbdQuotaExhaustedError):
        _concurrent_run(client)
    # Only pacing pauses, never a throttle wait.
    assert all(pause < 5 for pause in SLEPT)


def test_pacer_spaces_starts_and_shares_a_throttle() -> None:
    """Starts are a pause apart, and a throttle pushes every later start back."""
    now = [100.0]
    slept: list[float] = []
    pacer = _Pacer(1.0, clock=lambda: now[0], sleep=slept.append)
    pacer.wait_turn()
    pacer.wait_turn()
    pacer.wait_turn()
    assert slept == [1.0, 2.0]
    pacer.throttle(30.0)
    slept.clear()
    pacer.wait_turn()
    assert slept == [30.0]
