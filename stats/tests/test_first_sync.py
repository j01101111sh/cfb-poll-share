"""Tests for the automatic first sync."""

import logging
from collections.abc import Iterator
from datetime import date

import pytest

from core.models import SiteSetting
from core.services import runtime_settings, secret_settings
from stats.models import SyncRun
from stats.services import first_sync
from stats.services.sync_lock import SyncAlreadyRunningError
from stats.services.sync_registry import SyncRegistry, SyncResult, registry
from stats.tasks.first_sync import first_sync as first_sync_task
from stats.tasks.status_sync import status_sync as status_sync_task
from stats.tasks.weekly_sync import weekly_sync as weekly_sync_task
from stats.tests.factories import SyncRunFactory

pytestmark = pytest.mark.django_db

TODAY = date(2027, 1, 10)  # January bowl season, so the season is 2026


@pytest.fixture(autouse=True)
def clean_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Start without environment overrides and drop cached settings after."""
    for key in ("CFBD_API_KEY", "CFBD_BACKFILL_SEASONS", "SYNC_ENABLED"):
        monkeypatch.delenv(key, raising=False)
    runtime_settings.invalidate_cache()
    yield
    runtime_settings.invalidate_cache()


@pytest.fixture
def with_key() -> None:
    """Save a CFBD key."""
    secret_settings.set_secret("CFBD_API_KEY", "a-fake-key-for-tests")


@pytest.fixture
def fake_runs(monkeypatch: pytest.MonkeyPatch) -> list[tuple[SyncRun.Kind, int]]:
    """Replace ``run_sync`` with a recorder that creates succeeded runs."""
    calls: list[tuple[SyncRun.Kind, int]] = []

    def fake(kind: SyncRun.Kind, season: int) -> SyncRun:
        """Record the call and save a succeeded run."""
        calls.append((kind, season))
        return SyncRunFactory.create(kind=kind, season=season)

    monkeypatch.setattr(first_sync, "run_sync", fake)
    return calls


def test_backfill_seasons_defaults_to_one() -> None:
    """Only the current season is synced unless the admin asks for more."""
    assert runtime_settings.get_int("CFBD_BACKFILL_SEASONS") == 1
    assert first_sync.seasons_to_sync(TODAY) == [2026]


def test_more_seasons_count_back_from_the_current_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Three seasons are the current one and the two before it, newest first."""
    monkeypatch.setenv("CFBD_BACKFILL_SEASONS", "3")
    runtime_settings.invalidate_cache()
    assert first_sync.seasons_to_sync(TODAY) == [2026, 2025, 2024]


def test_estimate_counts_every_registered_resource_and_the_snapshot() -> None:
    """The estimate is each resource's season calls plus one /info per season."""
    fake = SyncRegistry()
    fake.register("a", lambda context: SyncResult(), season_calls=2)
    fake.register("b", lambda context: SyncResult())
    assert first_sync.estimate_calls(2, fake) == 2 * (3 + 1)


def test_real_registry_estimate_is_a_small_whole_number() -> None:
    """The shipped resources cost a bounded number of calls per season.

    Game stats are about 32 of them (two per week); the cap guards against a
    resource registering a runaway count.
    """
    assert 4 <= first_sync.estimate_calls(1, registry) <= 60


def test_nothing_happens_without_a_key(
    fake_runs: list[tuple[SyncRun.Kind, int]],
) -> None:
    """No key means no run and no calls."""
    assert first_sync.start_first_sync_if_due(TODAY) == []
    assert fake_runs == []


@pytest.mark.usefixtures("with_key")
def test_nothing_happens_when_syncs_are_off(
    fake_runs: list[tuple[SyncRun.Kind, int]],
) -> None:
    """SYNC_ENABLED=false stops the automatic start."""
    SiteSetting.objects.create(key="SYNC_ENABLED", value="false")
    runtime_settings.invalidate_cache()
    assert first_sync.start_first_sync_if_due(TODAY) == []
    assert fake_runs == []


@pytest.mark.usefixtures("with_key")
def test_any_earlier_run_means_it_is_not_the_first(
    fake_runs: list[tuple[SyncRun.Kind, int]],
) -> None:
    """A failed run still counts, so a bad key is not retried every 5 minutes."""
    SyncRunFactory.create(status=SyncRun.Status.FAILED)
    assert first_sync.start_first_sync_if_due(TODAY) == []
    assert fake_runs == []


@pytest.mark.usefixtures("with_key")
def test_first_sync_runs_the_current_season_in_full(
    fake_runs: list[tuple[SyncRun.Kind, int]],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """With a key and an empty ledger the current season syncs, and the estimate is logged first."""
    with caplog.at_level(logging.INFO, logger="stats.services.first_sync"):
        runs = first_sync.start_first_sync_if_due(TODAY)
    assert fake_runs == [(SyncRun.Kind.FULL, 2026)]
    assert len(runs) == 1
    assert "about" in caplog.text
    assert "CFBD calls" in caplog.text
    assert "2026" in caplog.text


@pytest.mark.usefixtures("with_key")
def test_backfill_seasons_run_as_backfills(
    fake_runs: list[tuple[SyncRun.Kind, int]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Older seasons follow as backfill runs."""
    monkeypatch.setenv("CFBD_BACKFILL_SEASONS", "2")
    runtime_settings.invalidate_cache()
    first_sync.start_first_sync_if_due(TODAY)
    assert fake_runs == [(SyncRun.Kind.FULL, 2026), (SyncRun.Kind.BACKFILL, 2025)]


@pytest.mark.usefixtures("with_key")
def test_a_failed_run_stops_the_remaining_seasons(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When the current season fails, older ones are not started."""
    monkeypatch.setenv("CFBD_BACKFILL_SEASONS", "2")
    runtime_settings.invalidate_cache()
    seen: list[int] = []

    def fake(kind: SyncRun.Kind, season: int) -> SyncRun:
        """Fail every run."""
        seen.append(season)
        return SyncRunFactory.create(
            kind=kind, season=season, status=SyncRun.Status.FAILED
        )

    monkeypatch.setattr(first_sync, "run_sync", fake)
    runs = first_sync.start_first_sync_if_due(TODAY)
    assert seen == [2026]
    assert len(runs) == 1


@pytest.mark.usefixtures("with_key")
def test_a_running_sync_defers_the_first_sync(monkeypatch: pytest.MonkeyPatch) -> None:
    """If another process holds the sync lock, nothing is recorded and no error escapes."""

    def busy(kind: SyncRun.Kind, season: int) -> SyncRun:
        """Pretend the lock is held."""
        raise SyncAlreadyRunningError("busy")

    monkeypatch.setattr(first_sync, "run_sync", busy)
    assert first_sync.start_first_sync_if_due(TODAY) == []


@pytest.mark.usefixtures("with_key")
def test_task_runs_the_first_sync(fake_runs: list[tuple[SyncRun.Kind, int]]) -> None:
    """Enqueuing the task starts the sync."""
    first_sync_task.enqueue()
    assert len(fake_runs) == 1
    assert fake_runs[0][0] == SyncRun.Kind.FULL


def test_task_is_scheduled_every_five_minutes() -> None:
    """The stats app schedules the check so a newly saved key is noticed."""
    from stats.schedules import RECURRING_JOBS

    jobs = {job.name: job for job in RECURRING_JOBS}
    assert jobs["stats.first_sync"].task is first_sync_task
    assert jobs["stats.weekly_sync"].task is weekly_sync_task
    assert jobs["stats.status_sync"].task is status_sync_task


def test_first_sync_logs_each_season_position(
    with_key: None,
    fake_runs: list[tuple[SyncRun.Kind, int]],
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The log says which season of the plan is starting and finishing."""
    monkeypatch.setenv("CFBD_BACKFILL_SEASONS", "2")
    runtime_settings.invalidate_cache()
    caplog.set_level("INFO")
    first_sync.start_first_sync_if_due(TODAY)
    assert "First sync: season 2026 (1 of 2) started" in caplog.messages
    assert "First sync: season 2025 (2 of 2) finished" in caplog.messages
