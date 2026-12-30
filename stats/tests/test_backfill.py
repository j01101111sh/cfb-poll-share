"""Tests for the historical backfill planner, runner and command."""

from collections.abc import Callable, Iterator
from datetime import date
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone
from pytest_django import DjangoAssertNumQueries

from core.services import runtime_settings
from stats.models import SyncRun
from stats.services import backfill, sync_log
from stats.services.cfbd_client import CfbdClient
from stats.services.sync_orchestrator import run_sync as real_run_sync
from stats.services.sync_registry import (
    SyncContext,
    SyncRegistry,
    SyncResult,
)
from stats.tasks.backfill import run_backfill as run_backfill_task
from stats.tests.factories import SyncRunFactory
from stats.tests.factories.api_call_log import ApiCallLogFactory
from stats.tests.test_sync_framework import _factory

pytestmark = pytest.mark.django_db

TODAY = date(2026, 12, 4)  # the 2026 season


@pytest.fixture(autouse=True)
def fresh_settings() -> Iterator[None]:
    """Drop cached runtime settings around each test."""
    runtime_settings.invalidate_cache()
    yield
    runtime_settings.invalidate_cache()


def _ok(context: SyncContext) -> SyncResult:
    """Succeed without doing anything."""
    return SyncResult()


@pytest.fixture
def small_registry(monkeypatch: pytest.MonkeyPatch) -> SyncRegistry:
    """A two-resource registry (3 + 2 calls) wired into the backfill module."""
    reg = SyncRegistry()
    reg.register("teams", _ok, season_calls=3)
    reg.register("games", _ok, depends_on=["teams"], season_calls=2)
    monkeypatch.setattr(backfill, "registry", reg)
    monkeypatch.setattr(backfill, "build_plan", _bind(reg))

    def run_with_fakes(
        kind: SyncRun.Kind,
        season: int,
        resources: list[str] | None = None,
        on_update: Callable[[SyncRun], None] | None = None,
    ) -> SyncRun:
        """Run through the real orchestrator with the small registry."""
        return real_run_sync(
            kind,
            season,
            resources=resources,
            sync_registry=reg,
            client_factory=_client,
            on_update=on_update,
        )

    monkeypatch.setattr(backfill, "run_sync", run_with_fakes)
    return reg


def _client(run_id: int) -> CfbdClient:
    """Build a fake client for the orchestrator."""
    return _factory(run_id)


def _bind(reg: SyncRegistry):  # noqa: ANN202  # helper returning the original function bound to ``reg``
    """Return ``build_plan`` with its registry argument defaulted to ``reg``."""
    original = backfill.build_plan

    def bound(  # noqa: ANN202  # mirrors build_plan
        seasons: list[int],
        sync_registry: SyncRegistry = reg,
        resources: list[str] | None = None,
    ):
        """Plan against ``reg``."""
        return original(seasons, sync_registry, resources)

    return bound


def test_parse_seasons_ranges_and_lists() -> None:
    """Ranges and lists merge into one newest-first list without repeats."""
    assert backfill.parse_seasons("2021,2023-2024,2024", TODAY) == [2024, 2023, 2021]


@pytest.mark.parametrize(
    "spec", ["abc", "22", "2025-2023", "1999", "2027", "2022-", ""]
)
def test_parse_seasons_rejects_bad_input(spec: str) -> None:
    """Bad syntax, backwards ranges and out-of-range seasons are refused."""
    with pytest.raises(backfill.SeasonSpecError):
        backfill.parse_seasons(spec, TODAY)


def test_plan_prices_each_season_and_the_quota(small_registry: SyncRegistry) -> None:
    """Each season costs its resources plus one snapshot, against the quota."""
    plan = backfill.build_plan([2024, 2025])
    assert [s.season for s in plan.seasons] == [2025, 2024]
    assert plan.seasons[0].calls == 3 + 2 + 1
    assert plan.total_calls == 12
    assert plan.limit == 1000
    assert plan.spendable == 950  # 95% of 1,000, nothing used
    assert plan.reserve == 50
    assert plan.fits


def test_plan_counts_calls_already_made(small_registry: SyncRegistry) -> None:
    """Calls this month shrink what is spendable."""
    ApiCallLogFactory.create_batch(100, requested_at=timezone.now())
    plan = backfill.build_plan([2025])
    assert plan.used == 100
    assert plan.spendable == 850


def test_loaded_season_costs_nothing(small_registry: SyncRegistry) -> None:
    """A season with a succeeded run is skipped by the plan."""
    SyncRunFactory.create(season=2025, kind=SyncRun.Kind.FULL)
    plan = backfill.build_plan([2025, 2024])
    assert plan.seasons[0].loaded
    assert plan.total_calls == 6


def test_interrupted_season_prices_only_unfinished_resources(
    small_registry: SyncRegistry,
) -> None:
    """A failed backfill run leaves its finished resources out of the plan."""
    SyncRunFactory.create(
        season=2025,
        kind=SyncRun.Kind.BACKFILL,
        status=SyncRun.Status.FAILED,
        completed_resources=["teams"],
    )
    season = backfill.build_plan([2025]).seasons[0]
    assert season.calls == 2 + 1


def test_run_backfill_runs_newest_first_and_skips_loaded(
    small_registry: SyncRegistry,
) -> None:
    """Loaded seasons are skipped and the rest run as backfill runs."""
    SyncRunFactory.create(season=2024, kind=SyncRun.Kind.FULL)
    result = backfill.run_backfill([2023, 2024, 2025])
    assert [run.season for run in result.ran] == [2025, 2023]
    assert all(run.kind == SyncRun.Kind.BACKFILL for run in result.ran)
    assert result.skipped_loaded == [2024]
    assert result.stopped == ""


def test_run_backfill_stops_before_the_reserve(
    small_registry: SyncRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A season that cannot finish above the reserve is not started."""
    monkeypatch.setenv("CFBD_MONTHLY_LIMIT", "11")
    runtime_settings.invalidate_cache()
    # 95% of 11 is 10 spendable. A season needs 6 (5 plus a snapshot) and really
    # logs 5, so the first fits and leaves 5 spendable, too few for the second.
    small_registry.register("teams", _spend(3), season_calls=3)
    small_registry.register("games", _spend(2), depends_on=["teams"], season_calls=2)
    result = backfill.run_backfill([2025, 2024])
    assert [run.season for run in result.ran] == [2025]
    assert "2024" in result.stopped
    assert not SyncRun.objects.filter(season=2024).exists()


def test_run_backfill_resumes_without_refetching(
    small_registry: SyncRegistry,
) -> None:
    """After a failure the next run skips the resources that finished."""
    calls: list[str] = []

    def teams(context: SyncContext) -> SyncResult:
        """Record and succeed."""
        calls.append("teams")
        return SyncResult()

    def flaky_games(context: SyncContext) -> SyncResult:
        """Fail the first time only."""
        calls.append("games")
        if calls.count("games") == 1:
            raise RuntimeError("boom")
        return SyncResult()

    small_registry.register("teams", teams, season_calls=3)
    small_registry.register("games", flaky_games, depends_on=["teams"], season_calls=2)
    first = backfill.run_backfill([2025])
    assert first.stopped.startswith("Season 2025 failed")
    assert [s.state for s in backfill.progress([2025], small_registry)] == ["failed"]
    second = backfill.run_backfill([2025])
    assert second.stopped == ""
    assert calls == ["teams", "games", "games"]
    assert backfill.progress([2025], small_registry)[0].state == "loaded"


def test_run_backfill_stops_on_a_failed_season(small_registry: SyncRegistry) -> None:
    """A failure stops the remaining seasons."""
    small_registry.register("teams", _boom, season_calls=1)
    result = backfill.run_backfill([2025, 2024])
    assert len(result.ran) == 1
    assert not SyncRun.objects.filter(season=2024).exists()


def _spend(count: int) -> Callable[[SyncContext], SyncResult]:
    """Return a resource sync that logs ``count`` calls, like a real one."""

    def sync(context: SyncContext) -> SyncResult:
        """Log the calls and succeed."""
        ApiCallLogFactory.create_batch(count, requested_at=timezone.now())
        return SyncResult()

    return sync


def _boom(context: SyncContext) -> SyncResult:
    """Always fail."""
    raise RuntimeError("boom")


def test_progress_pending_without_runs(small_registry: SyncRegistry) -> None:
    """A season never attempted is pending."""
    row = backfill.progress([2025], small_registry)[0]
    assert (row.state, row.finished_resources, row.total_resources) == (
        "pending",
        (),
        2,
    )


def test_command_dry_run_prints_plan_and_runs_nothing(
    small_registry: SyncRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    """--dry-run shows each resource and the quota, and starts nothing."""
    monkeypatch.setattr(backfill, "parse_seasons", lambda spec: [2025, 2024])
    out = StringIO()
    call_command("cfbd_backfill", "--seasons", "2024-2025", "--dry-run", stdout=out)
    text = out.getvalue()
    assert "Season 2025" in text
    assert "teams" in text
    assert "Plan total: 12 calls" in text
    assert "950 usable" in text
    assert not SyncRun.objects.exists()


def test_command_without_confirmation_runs_nothing(
    small_registry: SyncRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without --yes and with no terminal answer, nothing runs."""
    monkeypatch.setattr(backfill, "parse_seasons", lambda spec: [2025])

    def no_input(prompt: str) -> str:
        """Simulate a closed stdin."""
        raise EOFError

    monkeypatch.setattr("builtins.input", no_input)
    with pytest.raises(CommandError, match="Not confirmed"):
        call_command("cfbd_backfill", "--seasons", "2025", stdout=StringIO())
    assert not SyncRun.objects.exists()


def test_command_confirmed_enqueues_the_background_task(
    small_registry: SyncRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    """--yes hands the seasons to the task, which runs the backfill."""
    monkeypatch.setattr(backfill, "parse_seasons", lambda spec: [2025])
    monkeypatch.setattr("stats.tasks.backfill.backfill", backfill)
    out = StringIO()
    call_command("cfbd_backfill", "--seasons", "2025", "--yes", stdout=out)
    assert "started in the background" in out.getvalue()
    assert SyncRun.objects.get().kind == SyncRun.Kind.BACKFILL


def test_command_refuses_a_plan_that_breaks_the_reserve(
    small_registry: SyncRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A plan above the spendable quota fails before asking anything."""
    monkeypatch.setenv("CFBD_MONTHLY_LIMIT", "5")
    runtime_settings.invalidate_cache()
    monkeypatch.setattr(backfill, "parse_seasons", lambda spec: [2025])
    with pytest.raises(CommandError, match="before the reserve"):
        call_command("cfbd_backfill", "--seasons", "2025", "--yes", stdout=StringIO())


def test_command_rejects_a_bad_season_spec() -> None:
    """A bad --seasons value is a command error."""
    with pytest.raises(CommandError):
        call_command("cfbd_backfill", "--seasons", "nope", stdout=StringIO())


def test_task_runs_the_backfill(small_registry: SyncRegistry) -> None:
    """The task takes JSON seasons and runs them."""
    run_backfill_task.enqueue(seasons=[2025])
    assert SyncRun.objects.get().season == 2025


def test_partial_plan_prices_only_picked_resources(
    small_registry: SyncRegistry,
) -> None:
    """Picking some resources prices just those and never calls a season loaded."""
    SyncRunFactory.create(season=2024, kind=SyncRun.Kind.FULL)
    plan = backfill.build_plan([2024], resources=["games"])
    season = plan.seasons[0]
    assert [cost.resource for cost in season.resources] == ["games"]
    assert not season.loaded
    assert season.calls == 2 + 1


def test_picking_every_resource_is_a_full_backfill(
    small_registry: SyncRegistry,
) -> None:
    """All resources ticked is the same as no choice: whole seasons, as backfill runs."""
    result = backfill.run_backfill([2025], resources=["games", "teams"])
    assert result.ran[0].kind == SyncRun.Kind.BACKFILL
    assert result.ran[0].completed_resources == ["teams", "games"]


def test_partial_backfill_runs_as_incremental(small_registry: SyncRegistry) -> None:
    """A partial run does not mark the season loaded, so a full backfill still runs."""
    result = backfill.run_backfill([2025], resources=["teams"])
    assert result.ran[0].kind == SyncRun.Kind.INCREMENTAL
    assert result.ran[0].completed_resources == ["teams"]
    assert not backfill.build_plan([2025]).seasons[0].loaded


def test_progress_is_zero_before_anything_runs(small_registry: SyncRegistry) -> None:
    """Nothing run yet: 0 of 4 resources and no current item."""
    state = backfill.backfill_progress([2025, 2024], small_registry)
    assert (state.done, state.total, state.percent) == (0, 4, 0)
    assert (state.current, state.seasons_done, state.seasons_total) == ("", 0, 2)


def test_progress_counts_a_running_season_and_a_loaded_one(
    small_registry: SyncRegistry,
) -> None:
    """A loaded season is fully done; a running one counts its finished resources."""
    SyncRunFactory.create(season=2024, kind=SyncRun.Kind.BACKFILL)
    SyncRunFactory.create(
        season=2025,
        kind=SyncRun.Kind.BACKFILL,
        status=SyncRun.Status.RUNNING,
        completed_resources=["teams"],
    )
    state = backfill.backfill_progress([2025, 2024], small_registry)
    assert (state.done, state.total, state.percent) == (3, 4, 75)
    assert state.current == "2025 games"
    assert state.seasons_done == 1


def test_progress_is_complete_when_every_season_is_loaded(
    small_registry: SyncRegistry,
) -> None:
    """All seasons loaded: 100% and nothing running."""
    SyncRunFactory.create(season=2025, kind=SyncRun.Kind.BACKFILL)
    state = backfill.backfill_progress([2025], small_registry)
    assert (state.done, state.total, state.percent, state.current) == (2, 2, 100, "")


def test_run_backfill_reports_each_step_to_the_observer(
    small_registry: SyncRegistry,
) -> None:
    """The observer hears about the start and each finished resource."""
    seen: list[int] = []
    backfill.run_backfill(
        [2025], on_update=lambda run: seen.append(len(run.completed_resources))
    )
    assert seen == [0, 1, 2]


def test_a_failing_observer_does_not_fail_the_sync(
    small_registry: SyncRegistry,
) -> None:
    """Progress display is cosmetic: an observer that raises changes nothing."""

    def broken(run: SyncRun) -> None:
        """Always fail."""
        raise RuntimeError("display broke")

    result = backfill.run_backfill([2025], on_update=broken)
    assert result.stopped == ""
    assert result.ran[0].status == SyncRun.Status.SUCCEEDED


def test_foreground_command_prints_plain_lines_when_not_a_terminal(
    small_registry: SyncRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Redirected output gets progress text with no control characters."""
    monkeypatch.setattr(backfill, "parse_seasons", lambda spec: [2025])
    original = backfill.backfill_progress
    monkeypatch.setattr(
        backfill, "backfill_progress", lambda seasons: original(seasons, small_registry)
    )
    out = StringIO()  # StringIO.isatty() is False
    call_command(
        "cfbd_backfill", "--seasons", "2025", "--yes", "--foreground", stdout=out
    )
    text = out.getvalue()
    assert "100%" in text
    assert "2/2 resources" in text
    assert "\r" not in text
    assert "\x1b" not in text
    assert "Backfill finished." in text


def test_run_backfill_logs_season_and_resource_progress(
    small_registry: SyncRegistry, caplog: pytest.LogCaptureFixture
) -> None:
    """A plain log shows each season's position and each finished resource."""
    caplog.set_level("INFO")
    backfill.run_backfill([2023, 2024, 2025])
    lines = [record.getMessage() for record in caplog.records]
    assert "Backfill: season 2025 (1 of 3) started" in lines
    assert "Backfill: season 2025 (1 of 3) finished" in lines
    assert "Backfill: season 2023 (3 of 3) started" in lines
    done = [line for line in lines if line.startswith("Backfill 2024 (2 of 3): ")]
    assert done[0].startswith("Backfill 2024 (2 of 3): teams done, 1 of 2 resources (")
    assert "elapsed" in done[0]
    assert done[1].startswith("Backfill 2024 (2 of 3): games done, 2 of 2 resources")
    assert not any("\x1b" in line or "\r" in line for line in lines)


def test_run_backfill_logs_skipped_loaded_season(
    small_registry: SyncRegistry, caplog: pytest.LogCaptureFixture
) -> None:
    """A season that is already loaded is named in the log, not silently passed."""
    SyncRunFactory.create(season=2024, kind=SyncRun.Kind.FULL)
    caplog.set_level("INFO")
    backfill.run_backfill([2024])
    assert "Backfill: season 2024 (1 of 1) already loaded, skipped" in caplog.messages


def test_season_scope_logs_stopped_not_finished_on_error(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A season that raises is logged as stopped, never as finished."""
    caplog.set_level("INFO")
    tracker = sync_log.PlanTracker("Backfill", 2)
    with pytest.raises(RuntimeError), tracker.season_scope(2025, 1):
        raise RuntimeError("boom")
    assert "Backfill: season 2025 (1 of 2) stopped" in caplog.messages
    assert "Backfill: season 2025 (1 of 2) finished" not in caplog.messages


def test_timing_ignores_skipped_seasons() -> None:
    """Skipped seasons are not counted as work done when estimating time left."""
    now = [0.0]
    tracker = sync_log.PlanTracker("Backfill", 3, clock=lambda: now[0])
    tracker.index, tracker.skipped = 2, 1
    now[0] = 10.0
    # Two seasons of 4 resources run, 2 are done: 10s elapsed, 2 of 8 done.
    assert tracker.timing(2, 4) == "elapsed 10s, about 30s left"


@pytest.mark.django_db
def test_season_state_queries_do_not_grow_with_seasons(
    small_registry: SyncRegistry, django_assert_num_queries: DjangoAssertNumQueries
) -> None:
    """Progress reads every season's runs in one query."""
    seasons = [2022, 2023, 2024, 2025]
    for season in seasons:
        SyncRunFactory.create(
            season=season,
            kind=SyncRun.Kind.BACKFILL,
            status=SyncRun.Status.SUCCEEDED,
        )

    with django_assert_num_queries(1):
        rows = backfill.progress(seasons, small_registry)

    assert [row.state for row in rows] == ["loaded"] * len(seasons)
