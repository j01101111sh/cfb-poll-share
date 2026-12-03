"""Tests that every task logs its start, finish, duration and failure with its id."""

import logging
from collections.abc import Iterator

import pytest
from django.core.management import call_command
from django.test import override_settings

from core.tests.db_tasks import DATABASE_TASKS, IMMEDIATE_TASKS
from core.tests.sample_tasks import add, explode

LOGGER = "core.services.task_logging"


@pytest.fixture
def immediate_tasks() -> Iterator[None]:
    """Run tasks inline when enqueued, so their signals fire in the test."""
    with override_settings(TASKS=IMMEDIATE_TASKS):
        yield


def _messages(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    """Return the records from the task logging module."""
    return [record for record in caplog.records if record.name == LOGGER]


@pytest.mark.usefixtures("immediate_tasks")
def test_successful_task_logs_start_and_finish_with_id_and_duration(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A task that succeeds logs a start line and a finish line with its duration."""
    caplog.set_level(logging.INFO, logger=LOGGER)
    result = add.enqueue(2, 3)

    started, finished = _messages(caplog)
    assert started.levelno == logging.INFO
    assert f"task_id={result.id}" in started.getMessage()
    assert "task=core.tests.sample_tasks.add" in started.getMessage()
    assert "queue=default" in started.getMessage()
    assert finished.levelno == logging.INFO
    assert f"task_id={result.id}" in finished.getMessage()
    assert "status=SUCCESSFUL" in finished.getMessage()
    assert "duration_ms=" in finished.getMessage()
    assert "duration_ms=None" not in finished.getMessage()


@pytest.mark.usefixtures("immediate_tasks")
def test_failed_task_logs_an_error_with_the_exception_class(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A task that raises logs an ERROR naming the exception and the task id."""
    caplog.set_level(logging.INFO, logger=LOGGER)
    result = explode.enqueue()

    failed = _messages(caplog)[-1]
    assert failed.levelno == logging.ERROR
    assert f"task_id={result.id}" in failed.getMessage()
    assert "error=builtins.RuntimeError" in failed.getMessage()


# db_worker closes stale connections between tasks, which a test transaction
# cannot survive, so this test commits for real.
@pytest.mark.django_db(transaction=True)
def test_database_worker_tasks_are_logged_too(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Tasks run by ``db_worker`` go through the same log lines."""
    caplog.set_level(logging.INFO, logger=LOGGER)
    with override_settings(TASKS=DATABASE_TASKS):
        result = add.enqueue(1, 1)
        call_command("db_worker", batch=True, no_startup_delay=True, verbosity=0)

    finished = _messages(caplog)[-1]
    assert f"task_id={result.id}" in finished.getMessage()
    assert "status=SUCCESSFUL" in finished.getMessage()
