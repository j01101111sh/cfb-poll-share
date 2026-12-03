"""Tests for the scheduler tick: exactly-once enqueue, missed runs and locking.

These run on the real django-tasks-db backend, so an enqueue is a row in the
same transaction as the schedule state, and on a fixed clock passed as ``now``.
"""

import threading
from collections.abc import Iterator
from datetime import UTC, datetime, time, timedelta

import pytest
from django.db import connection, transaction
from django.test import override_settings
from django_tasks_db.models import DBTaskResult

from core.models import ScheduleState
from core.services import scheduler
from core.services.scheduler import run_forever, tick
from core.services.schedules import Daily, Every, RecurringJob
from core.tests.support.sample_tasks import noop, other_noop
from core.tests.support.task_backends import DATABASE_TASKS

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("database_tasks")]

NOW = datetime(2026, 12, 3, 6, 15, tzinfo=UTC)
FIVE_MINUTES = Every(timedelta(minutes=5))
NOOP_JOB = RecurringJob(name="test.noop", task=noop, schedule=FIVE_MINUTES)
OTHER_JOB = RecurringJob(name="test.other", task=other_noop, schedule=FIVE_MINUTES)


@pytest.fixture
def database_tasks() -> Iterator[None]:
    """Use the django-tasks-db backend instead of the test DummyBackend."""
    with override_settings(TASKS=DATABASE_TASKS):
        yield


def _jobs(*jobs: RecurringJob) -> dict[str, RecurringJob]:
    """Key ``jobs`` by name, as ``load_recurring_jobs`` does."""
    return {job.name: job for job in jobs}


def _make_due(name: str, due_at: datetime) -> None:
    """Move a job's next run to ``due_at``."""
    ScheduleState.objects.filter(name=name).update(next_run_at=due_at)


def _enqueued(task_path: str = "core.tests.support.sample_tasks.noop") -> int:
    """Count task rows enqueued for ``task_path``."""
    return DBTaskResult.objects.filter(task_path=task_path).count()


def test_first_tick_plans_a_new_job_without_running_it() -> None:
    """A newly declared job waits for its first slot instead of firing at once."""
    assert tick(_jobs(NOOP_JOB), NOW) == []
    state = ScheduleState.objects.get(name="test.noop")
    assert state.next_run_at == datetime(2026, 12, 3, 6, 20, tzinfo=UTC)
    assert state.spec == "every 300s"
    assert _enqueued() == 0


def test_due_job_is_enqueued_once_and_moves_to_next_slot() -> None:
    """A due job is enqueued once, and its state records the task and next slot."""
    jobs = _jobs(NOOP_JOB)
    tick(jobs, NOW)
    due_at = datetime(2026, 12, 3, 6, 20, tzinfo=UTC)

    assert tick(jobs, due_at) == ["test.noop"]
    assert tick(jobs, due_at) == []

    state = ScheduleState.objects.get(name="test.noop")
    task_row = DBTaskResult.objects.get(
        task_path="core.tests.support.sample_tasks.noop"
    )
    assert state.next_run_at == datetime(2026, 12, 3, 6, 25, tzinfo=UTC)
    assert state.last_enqueued_at == due_at
    assert state.last_task_id == str(task_row.id)


def test_missed_runs_after_an_outage_are_enqueued_once() -> None:
    """Three days of missed slots collapse into one run, protecting the CFBD quota."""
    jobs = _jobs(NOOP_JOB)
    tick(jobs, NOW)
    _make_due("test.noop", NOW - timedelta(days=3))

    assert tick(jobs, NOW) == ["test.noop"]
    assert _enqueued() == 1
    assert ScheduleState.objects.get(name="test.noop").next_run_at > NOW


def test_changed_schedule_is_replanned_without_firing() -> None:
    """When the code's schedule changes, the next run is planned from the new one."""
    tick(_jobs(NOOP_JOB), NOW)
    _make_due("test.noop", NOW - timedelta(minutes=1))
    daily = RecurringJob(name="test.noop", task=noop, schedule=Daily(time(9, 0), "UTC"))

    assert tick(_jobs(daily), NOW) == []
    state = ScheduleState.objects.get(name="test.noop")
    assert state.spec == "daily 09:00 UTC"
    assert state.next_run_at == datetime(2026, 12, 3, 9, 0, tzinfo=UTC)


def test_enqueue_and_state_update_share_a_transaction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If saving the state fails after enqueue, the enqueued task is rolled back."""
    jobs = _jobs(NOOP_JOB)
    tick(jobs, NOW)
    _make_due("test.noop", NOW)

    def fail_save(self: ScheduleState, **kwargs: object) -> None:
        """Simulate a failure after the task row was inserted."""
        raise RuntimeError("database went away")

    monkeypatch.setattr(ScheduleState, "save", fail_save)
    assert tick(jobs, NOW) == []
    monkeypatch.undo()

    assert _enqueued() == 0
    assert ScheduleState.objects.get(name="test.noop").next_run_at == NOW


def test_one_failing_job_does_not_block_the_others(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A job that cannot be enqueued stays due while other jobs still fire."""
    jobs = _jobs(NOOP_JOB, OTHER_JOB)
    tick(jobs, NOW)
    _make_due("test.noop", NOW)
    _make_due("test.other", NOW)
    real_fire = scheduler.fire_if_due

    def flaky_fire(job: RecurringJob, now: datetime) -> bool:
        """Fail for the noop job only."""
        if job.name == "test.noop":
            raise RuntimeError("cannot enqueue")
        return real_fire(job, now)

    monkeypatch.setattr(scheduler, "fire_if_due", flaky_fire)
    assert tick(jobs, NOW) == ["test.other"]
    assert ScheduleState.objects.get(name="test.noop").next_run_at == NOW


def test_jobs_removed_from_code_are_ignored() -> None:
    """A state row whose job is no longer declared never fires."""
    tick(_jobs(NOOP_JOB, OTHER_JOB), NOW)
    _make_due("test.other", NOW)
    assert tick(_jobs(NOOP_JOB), NOW) == []
    assert _enqueued("core.tests.support.sample_tasks.other_noop") == 0


def test_run_forever_ticks_until_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    """The loop ticks, survives a failing tick, and exits once stop is set."""
    stop = threading.Event()
    calls: list[int] = []

    def fake_tick(jobs: dict[str, RecurringJob]) -> list[str]:
        """Fail on the first call, stop the loop on the second."""
        calls.append(len(jobs))
        if len(calls) == 1:
            raise RuntimeError("database blip")
        stop.set()
        return []

    monkeypatch.setattr(scheduler, "tick", fake_tick)
    run_forever(_jobs(NOOP_JOB), interval_seconds=0, stop=stop)
    assert calls == [1, 1]


@pytest.mark.django_db(transaction=True)
def test_row_locked_by_another_scheduler_is_skipped() -> None:
    """While another scheduler holds a job's row, this one leaves the job alone."""
    jobs = _jobs(NOOP_JOB)
    tick(jobs, NOW)
    _make_due("test.noop", NOW)
    locked = threading.Event()
    release = threading.Event()

    def hold_lock() -> None:
        """Lock the job's row from a second connection, as another scheduler would."""
        try:
            with transaction.atomic():
                ScheduleState.objects.select_for_update().get(name="test.noop")
                locked.set()
                release.wait(timeout=10)
        finally:
            connection.close()

    holder = threading.Thread(target=hold_lock)
    holder.start()
    try:
        assert locked.wait(timeout=10)
        assert tick(jobs, NOW) == []
    finally:
        release.set()
        holder.join()

    assert _enqueued() == 0
    assert tick(jobs, NOW) == ["test.noop"]


@pytest.mark.django_db(transaction=True)
def test_concurrent_schedulers_enqueue_an_overdue_job_once() -> None:
    """Two schedulers ticking together enqueue a job three days overdue exactly once."""
    jobs = _jobs(NOOP_JOB)
    tick(jobs, NOW)
    _make_due("test.noop", NOW - timedelta(days=3))
    barrier = threading.Barrier(2)
    fired: list[list[str]] = []

    def run_scheduler() -> None:
        """Tick once, starting at the same moment as the other thread."""
        try:
            barrier.wait(timeout=10)
            fired.append(tick(jobs, NOW))
        finally:
            connection.close()

    threads = [threading.Thread(target=run_scheduler) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(fired) == [[], ["test.noop"]]
    assert _enqueued() == 1
    assert ScheduleState.objects.get(name="test.noop").next_run_at > NOW
