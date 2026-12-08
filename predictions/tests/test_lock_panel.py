"""Tests for the lock panel's data and the sweep records behind it."""

from datetime import UTC, datetime, timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from core.tests.factories import ScheduleStateFactory
from predictions.models import LockSweepRun
from predictions.services.lock_panel import (
    MISSED_ROW_LIMIT,
    SWEEP_JOB_NAME,
    build_lock_panel,
)
from predictions.services.lock_sweep import run_lock_sweep
from predictions.tests.factories import LockSweepRunFactory, MissedLockFactory

pytestmark = pytest.mark.django_db

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


def test_empty_panel_is_neutral() -> None:
    """With no sweep yet the panel has no warning and no next sweep."""
    panel = build_lock_panel(NOW)
    assert panel.last_sweep is None
    assert panel.next_sweep_at is None
    assert panel.warning is False


def test_recent_clean_sweep_has_no_warning() -> None:
    """A fresh sweep with nothing missed is healthy; the next run comes from the scheduler."""
    LockSweepRunFactory.create(finished_at=NOW - timedelta(minutes=2))
    due = NOW + timedelta(minutes=3)
    ScheduleStateFactory.create(name=SWEEP_JOB_NAME, next_run_at=due)
    panel = build_lock_panel(NOW)
    assert panel.warning is False
    assert panel.next_sweep_at == due


def test_old_sweep_is_stale() -> None:
    """A sweep older than the stale multiple of the interval warns."""
    LockSweepRunFactory.create(finished_at=NOW - timedelta(hours=1))
    panel = build_lock_panel(NOW)
    assert panel.stale is True
    assert panel.warning is True


def test_missed_lock_this_week_warns() -> None:
    """A missed lock inside the week warns, and an older one does not."""
    LockSweepRunFactory.create(finished_at=NOW - timedelta(minutes=1))
    MissedLockFactory.create(deadline=NOW - timedelta(days=8))
    assert build_lock_panel(NOW).warning is False
    MissedLockFactory.create(deadline=NOW - timedelta(days=1))
    panel = build_lock_panel(NOW)
    assert panel.warning is True
    assert panel.missed_total == 1
    assert panel.missed[0].deadline == NOW - timedelta(days=1)


def test_failed_model_warns() -> None:
    """A sweep that failed for a model warns even when it is fresh."""
    LockSweepRunFactory.create(finished_at=NOW - timedelta(minutes=1), failed_models=1)
    assert build_lock_panel(NOW).warning is True


def test_missed_rows_are_capped_but_counted() -> None:
    """The list is capped while the total counts every missed lock."""
    MissedLockFactory.create_batch(
        MISSED_ROW_LIMIT + 2, deadline=NOW - timedelta(days=1)
    )
    panel = build_lock_panel(NOW)
    assert panel.missed_total == MISSED_ROW_LIMIT + 2
    assert len(panel.missed) == MISSED_ROW_LIMIT


def test_query_count_is_constant() -> None:
    """Five missed locks cost the same number of queries as none."""
    with CaptureQueriesContext(connection) as empty:
        build_lock_panel(NOW)
    LockSweepRunFactory.create()
    MissedLockFactory.create_batch(5, deadline=NOW - timedelta(days=1))
    with CaptureQueriesContext(connection) as full:
        build_lock_panel(NOW)
    assert len(empty) == len(full) == 4


def test_sweep_records_a_run_and_prunes_old_ones() -> None:
    """Each sweep writes one record and drops those past the retention."""
    old = LockSweepRunFactory.create(
        finished_at=datetime.now(UTC) - timedelta(days=LockSweepRun.RETENTION_DAYS + 1)
    )
    run_lock_sweep()
    runs = list(LockSweepRun.objects.all())
    assert len(runs) == 1
    assert runs[0].pk != old.pk
    assert runs[0].failed_models == 0
