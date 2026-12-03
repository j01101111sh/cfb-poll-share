"""The scheduler: enqueue each due recurring job exactly once.

Each job is handled in its own transaction. The job's ``ScheduleState`` row is
locked with ``SELECT ... FOR UPDATE SKIP LOCKED``, the task is enqueued (with
django-tasks-db that is an ``INSERT`` in the same transaction), and
``next_run_at`` moves to the first slot after now. A second scheduler process
skips the locked row, so a run is never enqueued twice, and a scheduler that was
down for a while enqueues a missed job once rather than once per missed slot.
"""

import logging
import threading
from collections.abc import Mapping
from datetime import datetime

from django.db import close_old_connections, transaction
from django.utils import timezone

from core.models import ScheduleState
from core.services.schedules import RecurringJob

logger = logging.getLogger(__name__)


def sync_schedule_states(jobs: Mapping[str, RecurringJob], now: datetime) -> None:
    """Create a state row for each new job, and re-plan jobs whose schedule changed.

    A new job's first run is its first slot after ``now``, so deploying a new
    daily job does not run it straight away.
    """
    ScheduleState.objects.bulk_create(
        [
            ScheduleState(
                name=job.name,
                spec=job.schedule.describe(),
                next_run_at=job.schedule.next_after(now),
            )
            for job in jobs.values()
        ],
        # Another scheduler may create the same rows at the same moment.
        ignore_conflicts=True,
    )
    with transaction.atomic():
        states = ScheduleState.objects.select_for_update(skip_locked=True).filter(
            name__in=list(jobs)
        )
        for state in states:
            job = jobs[state.name]
            spec = job.schedule.describe()
            if state.spec == spec:
                continue
            logger.info(
                "Schedule for %s changed from %r to %r; replanning",
                state.name,
                state.spec,
                spec,
            )
            state.spec = spec
            state.next_run_at = job.schedule.next_after(now)
            state.save(update_fields=["spec", "next_run_at"])


def fire_if_due(job: RecurringJob, now: datetime) -> bool:
    """Enqueue ``job`` if it is due and no other scheduler holds it.

    Returns:
        True if this call enqueued the job.
    """
    with transaction.atomic():
        state = (
            ScheduleState.objects.select_for_update(skip_locked=True)
            .filter(name=job.name, next_run_at__lte=now)
            .first()
        )
        if state is None:
            return False
        result = job.task.enqueue()
        missed_since = state.next_run_at
        state.next_run_at = job.schedule.next_after(now)
        state.last_enqueued_at = now
        state.last_task_id = str(result.id)
        state.save(update_fields=["next_run_at", "last_enqueued_at", "last_task_id"])
    logger.info(
        "Enqueued recurring job %s task_id=%s due_at=%s next_run_at=%s",
        job.name,
        result.id,
        missed_since.isoformat(),
        state.next_run_at.isoformat(),
    )
    return True


def tick(jobs: Mapping[str, RecurringJob], now: datetime | None = None) -> list[str]:
    """Enqueue every due job once, and return the names this call enqueued.

    A job that fails to enqueue is logged and left due, so it is tried again on
    the next tick without blocking the other jobs.
    """
    now = timezone.now() if now is None else now
    sync_schedule_states(jobs, now)
    fired: list[str] = []
    for job in jobs.values():
        try:
            if fire_if_due(job, now):
                fired.append(job.name)
        except Exception:
            logger.exception("Could not enqueue recurring job %s", job.name)
    return fired


def run_forever(
    jobs: Mapping[str, RecurringJob],
    *,
    interval_seconds: float,
    stop: threading.Event,
) -> None:
    """Tick every ``interval_seconds`` until ``stop`` is set."""
    logger.info(
        "Scheduler started with %d jobs: %s", len(jobs), ", ".join(sorted(jobs))
    )
    while not stop.is_set():
        # A long-lived process must drop connections the database has closed.
        close_old_connections()
        try:
            tick(jobs)
        except Exception:
            # Keep the scheduler alive through a database blip.
            logger.exception("Scheduler tick failed")
        stop.wait(interval_seconds)
    logger.info("Scheduler stopped")
