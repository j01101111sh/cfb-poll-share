"""Tests for recurring job schedules and how jobs are declared."""

from datetime import UTC, datetime, time, timedelta
from types import ModuleType

import pytest

from core.schedules import RECURRING_JOBS
from core.services import schedules
from core.services.schedules import (
    Daily,
    Every,
    RecurringJob,
    Weekly,
    load_recurring_jobs,
)
from core.tests.support.sample_tasks import noop

NEW_YORK = "America/New_York"


def test_every_returns_next_slot_strictly_after_now() -> None:
    """An interval schedule returns the next slot, never ``now`` itself."""
    schedule = Every(timedelta(minutes=5))
    on_slot = datetime(2026, 12, 3, 6, 15, tzinfo=UTC)
    assert schedule.next_after(on_slot) == datetime(2026, 12, 3, 6, 20, tzinfo=UTC)
    between = datetime(2026, 12, 3, 6, 17, 30, tzinfo=UTC)
    assert schedule.next_after(between) == datetime(2026, 12, 3, 6, 20, tzinfo=UTC)


def test_every_slots_do_not_depend_on_when_asked() -> None:
    """Two processes asking at different moments in a slot agree on the next slot."""
    schedule = Every(timedelta(hours=1))
    early = datetime(2026, 12, 3, 6, 0, 1, tzinfo=UTC)
    late = datetime(2026, 12, 3, 6, 59, 59, tzinfo=UTC)
    assert schedule.next_after(early) == schedule.next_after(late)


@pytest.mark.parametrize(
    "interval", [timedelta(0), timedelta(seconds=-5), timedelta(milliseconds=1500)]
)
def test_every_rejects_bad_intervals(interval: timedelta) -> None:
    """Intervals must be positive whole seconds."""
    with pytest.raises(ValueError, match="whole number of seconds"):
        Every(interval)


def test_daily_runs_later_today_or_tomorrow() -> None:
    """A daily schedule picks today's time if it is still ahead, else tomorrow's."""
    schedule = Daily(time(4, 0), NEW_YORK)
    # 08:00 UTC is 03:00 in New York (EST), so 04:00 local is still ahead.
    before = datetime(2026, 12, 3, 8, 0, tzinfo=UTC)
    assert schedule.next_after(before) == datetime(2026, 12, 3, 9, 0, tzinfo=UTC)
    exactly = datetime(2026, 12, 3, 9, 0, tzinfo=UTC)
    assert schedule.next_after(exactly) == datetime(2026, 12, 4, 9, 0, tzinfo=UTC)


def test_daily_keeps_wall_clock_time_across_dst() -> None:
    """The local time stays fixed when New York moves its clocks forward."""
    schedule = Daily(time(4, 0), NEW_YORK)
    # DST starts on 2027-03-14; 04:00 EST is 09:00 UTC, 04:00 EDT is 08:00 UTC.
    saturday = datetime(2027, 3, 13, 10, 0, tzinfo=UTC)
    assert schedule.next_after(saturday) == datetime(2027, 3, 14, 8, 0, tzinfo=UTC)


def test_weekly_finds_next_matching_weekday() -> None:
    """A weekly schedule skips to the next chosen weekday."""
    # Sunday 06:00 in New York; 2026-12-03 is a Thursday.
    schedule = Weekly(6, time(6, 0), NEW_YORK)
    thursday = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
    assert schedule.next_after(thursday) == datetime(2026, 12, 6, 11, 0, tzinfo=UTC)


def test_weekly_waits_a_full_week_after_todays_slot() -> None:
    """Once this week's slot has passed, the next one is seven days later."""
    schedule = Weekly(3, time(6, 0), "UTC")
    just_after = datetime(2026, 12, 3, 6, 0, 1, tzinfo=UTC)
    assert schedule.next_after(just_after) == datetime(2026, 12, 10, 6, 0, tzinfo=UTC)


def test_weekly_rejects_bad_weekday() -> None:
    """Weekdays run from 0 (Monday) to 6 (Sunday)."""
    with pytest.raises(ValueError, match="weekday"):
        Weekly(7, time(6, 0), "UTC")


def test_descriptions_change_with_the_schedule() -> None:
    """Each schedule describes itself, so a changed schedule is noticed."""
    assert Every(timedelta(minutes=5)).describe() == "every 300s"
    assert Daily(time(4, 0), NEW_YORK).describe() == "daily 04:00 America/New_York"
    assert Weekly(6, time(6, 30), "UTC").describe() == "weekly 6 06:30 UTC"


def test_load_recurring_jobs_finds_core_jobs() -> None:
    """The core app's heartbeat, reaper and prune jobs are loaded."""
    jobs = load_recurring_jobs()
    assert {
        "core.worker_heartbeat",
        "core.fail_stale_tasks",
        "core.prune_task_results",
    } <= set(jobs)
    assert all(jobs[job.name] is job for job in RECURRING_JOBS)


def test_load_recurring_jobs_rejects_duplicate_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two jobs with the same name are a configuration error."""
    job = RecurringJob(name="dup", task=noop, schedule=Every(timedelta(minutes=1)))
    module = ModuleType("fake")
    module.__dict__["RECURRING_JOBS"] = (job, job)

    def fake_import(name: str) -> ModuleType:
        """Return the fake schedules module for the core app only."""
        if name == "core.schedules":
            return module
        raise ModuleNotFoundError(name=name)

    monkeypatch.setattr(schedules, "import_module", fake_import)
    with pytest.raises(ValueError, match="declared twice"):
        load_recurring_jobs()


@pytest.mark.parametrize("declared", [[], ("not a job",)])
def test_load_recurring_jobs_rejects_wrong_types(
    monkeypatch: pytest.MonkeyPatch, declared: object
) -> None:
    """``RECURRING_JOBS`` must be a tuple of ``RecurringJob``."""
    module = ModuleType("fake")
    module.__dict__["RECURRING_JOBS"] = declared

    def fake_import(name: str) -> ModuleType:
        """Return the fake schedules module for the core app only."""
        if name == "core.schedules":
            return module
        raise ModuleNotFoundError(name=name)

    monkeypatch.setattr(schedules, "import_module", fake_import)
    with pytest.raises(TypeError, match="RECURRING_JOBS"):
        load_recurring_jobs()


def test_load_recurring_jobs_reraises_broken_imports(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A schedules module that fails to import its own dependency is not hidden."""

    def fake_import(name: str) -> ModuleType:
        """Fail as if ``core.schedules`` imported a missing module."""
        raise ModuleNotFoundError(name="missing_dependency")

    monkeypatch.setattr(schedules, "import_module", fake_import)
    with pytest.raises(ModuleNotFoundError):
        load_recurring_jobs()
