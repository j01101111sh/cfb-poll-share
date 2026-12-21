"""Tests for quota snapshots, reconciliation and the budget guard."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import time_machine
from django.test import override_settings

from accounts.models import Notification, NotificationKind
from accounts.tests.factories import UserFactory
from core.models import SiteSetting
from core.services.runtime_settings import invalidate_cache
from stats.models import ApiCallLog, QuotaSnapshot, SyncRun
from stats.services import quota_monitor
from stats.services.cfbd_client import CfbdClient, JSONValue
from stats.services.cfbd_errors import CfbdBudgetPausedError
from stats.services.quota_monitor import BudgetLevel
from stats.services.sync_orchestrator import run_sync
from stats.services.sync_registry import (
    GAMES,
    TEAMS,
    SyncContext,
    SyncRegistry,
    SyncResult,
)
from stats.tasks.check_quota_on_create import check_quota_on_create
from stats.tasks.snapshot_quota import snapshot_quota
from stats.tests.factories import (
    ApiCallLogFactory,
    QuotaSnapshotFactory,
    SyncRunFactory,
)

pytestmark = pytest.mark.django_db

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
INFO: dict[str, JSONValue] = {
    "monthlyLimit": 1000,
    "usedCalls": 100,
    "remainingCalls": 900,
}


@pytest.fixture(autouse=True)
def _fresh_settings_cache() -> Iterator[None]:
    """Drop cached runtime settings around each test, since rows roll back."""
    invalidate_cache()
    yield
    invalidate_cache()


def _client(body: object, status: int = 200) -> CfbdClient:
    """Build a client whose every response is ``body``."""
    transport = httpx.MockTransport(lambda request: httpx.Response(status, json=body))
    return CfbdClient(
        api_key="test-key-0123456789",
        base_url="https://cfbd.test",
        transport=transport,
        sleep=lambda _: None,
    )


def _log_calls(count: int, at: datetime = NOW) -> None:
    """Add ``count`` ledger rows at ``at``."""
    ApiCallLog.objects.bulk_create(
        [ApiCallLogFactory.build(requested_at=at) for _ in range(count)]
    )


def _set(key: str, value: str) -> None:
    """Save a runtime setting row and drop the cache."""
    SiteSetting.objects.create(key=key, value=value)
    invalidate_cache()


def _set_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the site a CFBD key through the environment and drop the cache."""
    monkeypatch.setenv("CFBD_API_KEY", "test-key-0123456789")
    invalidate_cache()


def test_parse_info_reads_all_fields() -> None:
    """A full body gives limit, used, remaining and the reset time."""
    body: JSONValue = {**INFO, "resetsAt": "2027-01-01T00:00:00Z"}
    assert quota_monitor.parse_info(body) == (
        1000,
        100,
        900,
        datetime(2027, 1, 1, tzinfo=UTC),
    )


def test_parse_info_derives_used_and_tolerates_nulls() -> None:
    """Used comes from limit minus remaining; null or odd bodies give None."""
    assert quota_monitor.parse_info({"limit": 1000, "remaining": 400})[:3] == (
        1000,
        600,
        400,
    )
    assert quota_monitor.parse_info({"limit": None, "usedCalls": None}) == (
        None,
        None,
        None,
        None,
    )
    assert quota_monitor.parse_info(["not", "a", "dict"]) == (None, None, None, None)


@time_machine.travel(NOW, tick=False)
def test_take_snapshot_stores_reading_and_ledger_count() -> None:
    """The snapshot holds CFBD's figures and our own month count; /info is logged."""
    _log_calls(3)
    run = SyncRunFactory.create()
    snapshot = quota_monitor.take_snapshot(
        _client(INFO), QuotaSnapshot.Source.SYNC, sync_run=run
    )
    assert (snapshot.limit, snapshot.used, snapshot.remaining) == (1000, 100, 900)
    # Three seeded rows plus the /info call itself.
    assert snapshot.local_calls == 4
    assert snapshot.sync_run == run
    assert ApiCallLog.objects.filter(endpoint="/info").count() == 1


@time_machine.travel(NOW, tick=False)
def test_take_snapshot_with_null_counts() -> None:
    """A body without counts still stores a snapshot with nulls."""
    snapshot = quota_monitor.take_snapshot(_client({}), QuotaSnapshot.Source.MANUAL)
    assert snapshot.used is None
    assert snapshot.limit is None


@time_machine.travel(NOW, tick=False)
def test_reconciliation_warns_when_cfbd_counts_more(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A used count above the ledger's is logged as a shared key."""
    with caplog.at_level("WARNING"):
        quota_monitor.take_snapshot(_client(INFO), QuotaSnapshot.Source.DAILY)
    assert "something else is using this key" in caplog.text


@time_machine.travel(NOW, tick=False)
def test_budget_uses_the_larger_of_ledger_and_snapshot() -> None:
    """Calls CFBD saw from elsewhere count; later local calls are added."""
    QuotaSnapshotFactory(taken_at=NOW - timedelta(hours=2), used=500)
    _log_calls(10, at=NOW - timedelta(hours=1))
    status = quota_monitor.budget_status(NOW)
    assert (status.used, status.limit, status.level) == (510, 1000, BudgetLevel.OK)


@time_machine.travel(NOW, tick=False)
def test_budget_uses_the_ledger_when_it_is_larger() -> None:
    """A stale snapshot never lowers the figure below the ledger count."""
    QuotaSnapshotFactory(taken_at=NOW - timedelta(days=1), used=0)
    _log_calls(20, at=NOW - timedelta(days=2))
    assert quota_monitor.budget_status(NOW).used == 20


@time_machine.travel(NOW, tick=False)
def test_last_months_snapshot_is_ignored() -> None:
    """A snapshot from before this month neither sets the limit nor the usage."""
    QuotaSnapshotFactory(
        taken_at=datetime(2026, 11, 30, tzinfo=UTC), used=900, limit=2000
    )
    status = quota_monitor.budget_status(NOW)
    assert (status.used, status.limit) == (0, 1000)


@pytest.mark.parametrize(
    ("calls", "level"),
    [
        (799, BudgetLevel.OK),
        (800, BudgetLevel.WARNING),
        (949, BudgetLevel.WARNING),
        (950, BudgetLevel.PAUSED),
    ],
)
@time_machine.travel(NOW, tick=False)
def test_default_thresholds(calls: int, level: BudgetLevel) -> None:
    """Warn at 80% and pause at 95% of the default 1,000 calls."""
    _log_calls(calls)
    assert quota_monitor.budget_status(NOW).level is level


@time_machine.travel(NOW, tick=False)
def test_thresholds_and_limit_are_configurable() -> None:
    """Runtime settings move the limit and both thresholds."""
    _set("CFBD_MONTHLY_LIMIT", "100")
    _set("QUOTA_WARN_PERCENT", "10")
    _set("QUOTA_PAUSE_PERCENT", "20")
    _log_calls(10)
    assert quota_monitor.budget_status(NOW).level is BudgetLevel.WARNING
    _log_calls(10)
    assert quota_monitor.budget_status(NOW).level is BudgetLevel.PAUSED


@time_machine.travel(NOW, tick=False)
def test_warn_above_pause_is_clamped() -> None:
    """A warn threshold over the pause one cannot hide the pause level."""
    _set("QUOTA_WARN_PERCENT", "99")
    _log_calls(950)
    assert quota_monitor.budget_status(NOW).level is BudgetLevel.PAUSED


@time_machine.travel(NOW, tick=False)
def test_ensure_budget_pauses_only_non_essential_work() -> None:
    """At the pause threshold essential syncs pass and others raise."""
    _log_calls(960)
    assert quota_monitor.ensure_budget(essential=True).level is BudgetLevel.PAUSED
    with pytest.raises(CfbdBudgetPausedError):
        quota_monitor.ensure_budget(essential=False)


@time_machine.travel(NOW, tick=False)
def test_snapshot_after_sync_is_rate_limited() -> None:
    """A second snapshot inside the minimum interval is skipped."""
    run = SyncRunFactory.create()
    assert quota_monitor.snapshot_after_sync(_client(INFO), run) is not None
    assert quota_monitor.snapshot_after_sync(_client(INFO), run) is None
    assert QuotaSnapshot.objects.count() == 1
    with time_machine.travel(NOW + timedelta(hours=7), tick=False):
        assert quota_monitor.snapshot_after_sync(_client(INFO), run) is not None


@time_machine.travel(NOW, tick=False)
def test_scheduled_snapshot_waits_for_the_default_week() -> None:
    """With the default 7 days, a snapshot 6 days old is fresh and 8 days is not."""
    QuotaSnapshotFactory(taken_at=NOW - timedelta(days=6))
    assert quota_monitor.snapshot_scheduled(_client(INFO)) is None
    QuotaSnapshot.objects.update(taken_at=NOW - timedelta(days=8))
    assert quota_monitor.snapshot_scheduled(_client(INFO)) is not None


@time_machine.travel(NOW, tick=False)
def test_scheduled_snapshot_follows_the_refresh_interval_setting() -> None:
    """A shorter ``QUOTA_REFRESH_INTERVAL_DAYS`` makes a 2 day old snapshot stale."""
    QuotaSnapshotFactory(taken_at=NOW - timedelta(days=2))
    assert quota_monitor.snapshot_scheduled(_client(INFO)) is None
    _set("QUOTA_REFRESH_INTERVAL_DAYS", "1")
    assert quota_monitor.snapshot_scheduled(_client(INFO)) is not None


def test_snapshot_now_ignores_a_fresh_snapshot() -> None:
    """A manual check takes a snapshot even when the latest one is new."""
    QuotaSnapshotFactory(taken_at=datetime.now(UTC))
    snapshot = quota_monitor.snapshot_now(_client(INFO))
    assert snapshot.source == QuotaSnapshot.Source.MANUAL
    assert QuotaSnapshot.objects.count() == 2


def test_creation_check_is_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without the setting a key alone does not make the creation check due."""
    _set_key(monkeypatch)
    assert not quota_monitor.check_on_creation_is_due()


def test_creation_check_needs_a_key_and_no_earlier_info_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """It is due once, for a key, until any ``/info`` call has been logged."""
    monkeypatch.delenv("CFBD_API_KEY", raising=False)
    _set("QUOTA_CHECK_ON_CREATE", "true")
    assert not quota_monitor.check_on_creation_is_due()
    _set_key(monkeypatch)
    assert quota_monitor.check_on_creation_is_due()
    ApiCallLogFactory(endpoint="/info")
    assert not quota_monitor.check_on_creation_is_due()


def test_creation_task_snapshots_even_when_sync_is_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The creation check ignores ``SYNC_ENABLED`` and stores a manual snapshot."""
    _set("QUOTA_CHECK_ON_CREATE", "true")
    _set_key(monkeypatch)
    _set("SYNC_ENABLED", "false")
    monkeypatch.setattr(
        "stats.services.quota_monitor.build_client",
        lambda max_retries=None: _client(INFO),
    )
    check_quota_on_create.call()
    assert QuotaSnapshot.objects.get().source == QuotaSnapshot.Source.MANUAL


def test_creation_task_does_nothing_when_not_due(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With the setting off the task never builds a client."""

    def boom(max_retries: int | None = None) -> None:
        """Fail if called."""
        raise AssertionError("client built")

    monkeypatch.setattr("stats.services.quota_monitor.build_client", boom)
    check_quota_on_create.call()
    assert not QuotaSnapshot.objects.exists()


def test_creation_task_swallows_a_failed_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A refused key is logged, stores nothing and does not raise."""
    _set("QUOTA_CHECK_ON_CREATE", "true")
    _set_key(monkeypatch)
    monkeypatch.setattr(
        "stats.services.quota_monitor.build_client",
        lambda max_retries=None: _client({}, status=401),
    )
    check_quota_on_create.call()
    assert not QuotaSnapshot.objects.exists()


def _registry(calls: list[str]) -> SyncRegistry:
    """Register an ordinary teams sync and an essential games sync."""
    reg = SyncRegistry()

    def make(name: str) -> object:
        """Build a sync that records its name."""

        def sync(context: SyncContext) -> SyncResult:
            """Record the call."""
            calls.append(name)
            return SyncResult()

        return sync

    reg.register(TEAMS, make(TEAMS))  # ty: ignore[invalid-argument-type]  # make returns a plain callable
    reg.register(GAMES, make(GAMES), essential=True)  # ty: ignore[invalid-argument-type]  # same
    return reg


@time_machine.travel(NOW, tick=False)
def test_sync_pauses_non_essential_resources_at_the_threshold() -> None:
    """At 95% the teams sync fails the run and the essential one is never reached first."""
    _log_calls(960)
    calls: list[str] = []
    run = run_sync(
        SyncRun.Kind.INCREMENTAL,
        2026,
        sync_registry=_registry(calls),
        client_factory=lambda run_id: _client({}),
    )
    assert run.status == SyncRun.Status.FAILED
    assert run.failed_resource == TEAMS
    assert "budget guard" in run.error
    assert calls == []


@time_machine.travel(NOW, tick=False)
def test_essential_resource_runs_while_paused() -> None:
    """Selecting only the essential resource lets it run at 95%."""
    _log_calls(960)
    calls: list[str] = []
    run = run_sync(
        SyncRun.Kind.INCREMENTAL,
        2026,
        resources=[GAMES],
        sync_registry=_registry(calls),
        client_factory=lambda run_id: _client(INFO),
    )
    assert run.status == SyncRun.Status.SUCCEEDED
    assert calls == [GAMES]


@time_machine.travel(NOW, tick=False)
def test_run_records_a_snapshot_and_survives_a_failing_one() -> None:
    """A snapshot follows the run; if /info fails the run is unaffected."""
    calls: list[str] = []
    run = run_sync(
        SyncRun.Kind.INCREMENTAL,
        2026,
        resources=[TEAMS],
        sync_registry=_registry(calls),
        client_factory=lambda run_id: _client(INFO),
    )
    assert QuotaSnapshot.objects.get().sync_run == run
    QuotaSnapshot.objects.all().delete()
    run = run_sync(
        SyncRun.Kind.INCREMENTAL,
        2026,
        week=2,
        resources=[TEAMS],
        sync_registry=_registry(calls),
        client_factory=lambda run_id: _client({}, status=500),
    )
    assert run.status == SyncRun.Status.SUCCEEDED
    assert not QuotaSnapshot.objects.exists()


@override_settings(CFBD_MAX_RETRIES=0)
def test_snapshot_task_skips_when_sync_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With SYNC_ENABLED off the task never builds a client."""
    _set("SYNC_ENABLED", "false")

    def boom() -> None:
        """Fail if called."""
        raise AssertionError("client built")

    monkeypatch.setattr("stats.tasks.snapshot_quota.build_client", boom)
    snapshot_quota.call()


def test_snapshot_task_takes_a_daily_snapshot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The task stores a scheduled snapshot through the client."""
    monkeypatch.setattr(
        "stats.tasks.snapshot_quota.build_client", lambda: _client(INFO)
    )
    snapshot_quota.call()
    assert QuotaSnapshot.objects.get().source == QuotaSnapshot.Source.DAILY


@time_machine.travel(NOW, tick=False)
def test_a_quota_warning_alerts_staff_once_a_month() -> None:
    """Staff hear about a warning level once, however many snapshots follow."""
    staff = UserFactory.create(staff=True)
    UserFactory.create()
    _log_calls(850)
    for _ in range(2):
        quota_monitor.take_snapshot(_client({}), QuotaSnapshot.Source.DAILY)
    note = Notification.objects.get()
    assert (note.recipient, note.kind) == (staff, NotificationKind.QUOTA_WARNING)


@time_machine.travel(NOW, tick=False)
def test_a_failed_sync_alerts_staff() -> None:
    """A failed run tells staff where it failed."""
    staff = UserFactory.create(staff=True)
    _log_calls(960)
    run = run_sync(
        SyncRun.Kind.INCREMENTAL,
        2026,
        sync_registry=_registry([]),
        client_factory=lambda run_id: _client({}),
    )
    note = Notification.objects.get(kind=NotificationKind.SYNC_FAILED)
    assert note.recipient == staff
    assert run.failed_resource in note.title
