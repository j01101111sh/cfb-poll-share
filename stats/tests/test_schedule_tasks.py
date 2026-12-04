"""Tests that the weekly and status tasks hand ``now`` to the schedule service."""

from datetime import UTC, datetime

import pytest

from core.tests.support.clock import frozen_clock
from stats.services import sync_schedule
from stats.tasks.status_sync import status_sync
from stats.tasks.weekly_sync import weekly_sync

NOW = datetime(2026, 10, 7, 9, 0, tzinfo=UTC)


def test_weekly_task_runs_the_weekly_sync(monkeypatch: pytest.MonkeyPatch) -> None:
    """The task calls the service with the current time."""
    seen: list[datetime] = []
    monkeypatch.setattr(
        sync_schedule, "run_weekly_sync", lambda now: seen.append(now) or []
    )
    with frozen_clock(NOW):
        weekly_sync.func()
    assert seen == [NOW]


def test_status_task_runs_the_status_sync(monkeypatch: pytest.MonkeyPatch) -> None:
    """The task calls the service with the current time."""
    seen: list[datetime] = []
    monkeypatch.setattr(
        sync_schedule, "run_status_sync", lambda now: seen.append(now) or []
    )
    with frozen_clock(NOW):
        status_sync.func()
    assert seen == [NOW]
