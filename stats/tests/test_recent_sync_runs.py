"""Tests for the recent sync runs list and its formatting helpers."""

from datetime import UTC, datetime, timedelta

import pytest

from stats.models import SyncRun
from stats.services.recent_sync_runs import (
    RECENT_RUN_LIMIT,
    describe_run_scope,
    format_duration,
    recent_runs,
)
from stats.tests.factories import SyncRunFactory

START = datetime(2026, 12, 3, 6, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("duration", "expected"),
    [
        (None, "—"),
        (timedelta(seconds=12), "12s"),
        (timedelta(minutes=3, seconds=5), "3m 05s"),
        (timedelta(hours=1, minutes=2, seconds=30), "1h 02m"),
        (timedelta(seconds=-5), "0s"),
    ],
)
def test_format_duration(duration: timedelta | None, expected: str) -> None:
    """Durations read as the largest two units; unknown shows a dash."""
    assert format_duration(duration) == expected


@pytest.mark.django_db
def test_recent_runs_are_newest_first_and_limited() -> None:
    """Only the newest runs come back, with durations for finished ones."""
    for index in range(RECENT_RUN_LIMIT + 2):
        SyncRunFactory.create(
            started_at=START + timedelta(hours=index),
            finished_at=START + timedelta(hours=index, minutes=5),
        )
    rows = recent_runs()
    assert len(rows) == RECENT_RUN_LIMIT
    assert rows[0].run.started_at > rows[-1].run.started_at
    assert rows[0].duration == timedelta(minutes=5)


@pytest.mark.django_db
def test_running_run_has_no_duration() -> None:
    """A run with no finish time has an unknown duration."""
    SyncRunFactory.create(status=SyncRun.Status.RUNNING, finished_at=None)
    assert recent_runs()[0].duration is None


@pytest.mark.django_db
def test_describe_run_scope() -> None:
    """The scope names the season, and the week when there is one."""
    whole = SyncRunFactory.build(kind=SyncRun.Kind.INCREMENTAL, week=None)
    weekly = SyncRunFactory.build(kind=SyncRun.Kind.INCREMENTAL, week=5)
    assert describe_run_scope(whole) == "Incremental 2026"
    assert describe_run_scope(weekly) == "Incremental 2026 wk 5"
