"""Recurring job declarations: when a job runs, and which task it enqueues.

Each installed app may define a ``schedules`` module with a
``RECURRING_JOBS`` tuple of :class:`RecurringJob`. The scheduler loads them all
with :func:`load_recurring_jobs`. Schedules are an interval, or a daily or weekly
wall-clock time in a named time zone, so no cron library is needed.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from importlib import import_module
from typing import Protocol
from zoneinfo import ZoneInfo

from django.apps import apps
from django.tasks import Task

logger = logging.getLogger(__name__)

# Interval slots are counted from this instant, so they do not drift with
# restarts and every scheduler process computes the same slots.
_EPOCH = datetime(2000, 1, 1, tzinfo=UTC)

# The module each app may provide, and the name it must export.
SCHEDULES_MODULE = "schedules"
SCHEDULES_ATTRIBUTE = "RECURRING_JOBS"


class Schedule(Protocol):
    """When a recurring job is due."""

    def next_after(self, now: datetime) -> datetime:
        """Return the first run time strictly after ``now``, as an aware UTC datetime."""
        ...

    def describe(self) -> str:
        """Return a stable description, stored to notice when a schedule changes."""
        ...


@dataclass(frozen=True, slots=True)
class Every:
    """Run at a fixed interval, on slots counted from a fixed epoch."""

    interval: timedelta

    def __post_init__(self) -> None:
        """Reject intervals that are not positive whole seconds.

        Raises:
            ValueError: If the interval is under one second or has a fraction.
        """
        if self.interval < timedelta(seconds=1) or self.interval.microseconds:
            raise ValueError("interval must be a positive whole number of seconds")

    def next_after(self, now: datetime) -> datetime:
        """Return the first interval slot strictly after ``now``."""
        elapsed = now - _EPOCH
        slots = elapsed // self.interval + 1
        return _EPOCH + slots * self.interval

    def describe(self) -> str:
        """Return ``every <seconds>s``."""
        return f"every {int(self.interval.total_seconds())}s"


@dataclass(frozen=True, slots=True)
class Daily:
    """Run once a day at a wall-clock time in a named time zone."""

    at: time
    time_zone: str

    def next_after(self, now: datetime) -> datetime:
        """Return the next ``at`` in ``time_zone`` strictly after ``now``."""
        return _next_wall_clock(now, self.at, self.time_zone, weekday=None)

    def describe(self) -> str:
        """Return ``daily HH:MM <zone>``."""
        return f"daily {self.at.isoformat('minutes')} {self.time_zone}"


@dataclass(frozen=True, slots=True)
class Weekly:
    """Run once a week on a weekday (Monday is 0) at a wall-clock time."""

    weekday: int
    at: time
    time_zone: str

    def __post_init__(self) -> None:
        """Reject weekdays outside 0 to 6.

        Raises:
            ValueError: If ``weekday`` is not 0 (Monday) to 6 (Sunday).
        """
        if not 0 <= self.weekday <= 6:
            raise ValueError("weekday must be 0 (Monday) to 6 (Sunday)")

    def next_after(self, now: datetime) -> datetime:
        """Return the next ``weekday`` at ``at`` in ``time_zone`` strictly after ``now``."""
        return _next_wall_clock(now, self.at, self.time_zone, weekday=self.weekday)

    def describe(self) -> str:
        """Return ``weekly <weekday> HH:MM <zone>``."""
        return f"weekly {self.weekday} {self.at.isoformat('minutes')} {self.time_zone}"


def _next_wall_clock(
    now: datetime, at: time, time_zone: str, *, weekday: int | None
) -> datetime:
    """Return the first local ``at`` (on ``weekday``, if given) after ``now``, in UTC.

    Each candidate is built from a local date rather than by adding a timedelta
    to an aware datetime, so the wall-clock time holds across DST changes.
    """
    zone = ZoneInfo(time_zone)
    start: date = now.astimezone(zone).date()
    # Today plus the next seven days always holds the next matching slot.
    for offset in range(8):
        day = start + timedelta(days=offset)
        if weekday is not None and day.weekday() != weekday:
            continue
        candidate = datetime.combine(day, at, tzinfo=zone).astimezone(UTC)
        if candidate > now:
            return candidate
    raise AssertionError("no slot found in eight days")  # pragma: no cover


@dataclass(frozen=True, slots=True)
class RecurringJob:
    """A task the scheduler enqueues, with no arguments, on a schedule."""

    name: str
    task: Task[[], object]
    schedule: Schedule


def load_recurring_jobs() -> dict[str, RecurringJob]:
    """Collect ``RECURRING_JOBS`` from every installed app's ``schedules`` module.

    Raises:
        TypeError: If a ``RECURRING_JOBS`` is not a tuple of jobs.
        ValueError: If two jobs share a name.
    """
    jobs: dict[str, RecurringJob] = {}
    for app_config in apps.get_app_configs():
        module_name = f"{app_config.name}.{SCHEDULES_MODULE}"
        try:
            module = import_module(module_name)
        except ModuleNotFoundError as exc:
            # Only a missing schedules module is fine; a broken import is not.
            if exc.name != module_name:
                raise
            continue
        declared: object = getattr(module, SCHEDULES_ATTRIBUTE, ())
        if not isinstance(declared, tuple):
            raise TypeError(f"{module_name}.{SCHEDULES_ATTRIBUTE} must be a tuple")
        for job in declared:
            if not isinstance(job, RecurringJob):
                raise TypeError(
                    f"{module_name}.{SCHEDULES_ATTRIBUTE} holds {job!r}, "
                    "not a RecurringJob"
                )
            if job.name in jobs:
                raise ValueError(f"Recurring job {job.name!r} is declared twice")
            jobs[job.name] = job
    logger.debug("Loaded %d recurring jobs", len(jobs))
    return jobs
