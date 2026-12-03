"""Tests for the task backends used by the test suite."""

from datetime import UTC, datetime
from typing import Any

import pytest
from django.conf import settings

from core.tests.support.sample_tasks import add_numbers
from core.tests.support.task_backends import (
    IMMEDIATE_BACKEND,
    default_backend,
    dummy_results,
    is_immediate,
)


def test_tests_use_the_immediate_backend() -> None:
    """The test settings run tasks in-process with ``ImmediateBackend``."""
    assert settings.TASKS["default"]["BACKEND"] == IMMEDIATE_BACKEND
    assert is_immediate(default_backend())


def test_enqueued_task_runs_immediately() -> None:
    """Enqueuing runs the task at once and stores its return value."""
    result = add_numbers.enqueue(2, 3)
    assert result.status == "SUCCESSFUL"
    assert result.return_value == 5


def test_enqueued_tasks_fixture_records_without_running(
    enqueued_tasks: list[Any],
) -> None:
    """With ``enqueued_tasks``, a task is recorded with its arguments, not run."""
    kickoff = datetime(2026, 9, 5, 16, 0, tzinfo=UTC)
    add_numbers.using(run_after=kickoff).enqueue(4, right=5)
    assert len(enqueued_tasks) == 1
    queued = enqueued_tasks[0]
    assert queued.status == "READY"
    assert queued.task.func is add_numbers.func
    assert queued.args == [4]
    assert queued.kwargs == {"right": 5}
    assert queued.task.run_after == kickoff


def test_immediate_backend_is_restored_after_the_fixture() -> None:
    """A later test is back on ``ImmediateBackend``."""
    assert is_immediate(default_backend())


def test_dummy_results_refuses_other_backends() -> None:
    """Asking an immediate backend for recorded results is a mistake."""
    with pytest.raises(TypeError, match="DummyBackend"):
        dummy_results(default_backend())
