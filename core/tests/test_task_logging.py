"""Tests that every task logs its start, finish, duration and failure with its id."""

import logging

import pytest
from django.core.management import call_command
from django.test import override_settings

from core.tests.support.sample_tasks import add_numbers, explode
from core.tests.support.task_backends import DATABASE_TASKS

LOGGER = "core.services.task_logging"


def _messages(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    """Return the records from the task logging module."""
    return [record for record in caplog.records if record.name == LOGGER]


def test_successful_task_logs_start_and_finish_with_id_and_duration(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A task that succeeds logs a start line and a finish line with its duration."""
    caplog.set_level(logging.INFO, logger=LOGGER)
    result = add_numbers.enqueue(2, 3)

    started, finished = _messages(caplog)
    assert started.levelno == logging.INFO
    assert f"task_id={result.id}" in started.getMessage()
    assert "task=core.tests.support.sample_tasks.add_numbers" in started.getMessage()
    assert "queue=default" in started.getMessage()
    assert finished.levelno == logging.INFO
    assert f"task_id={result.id}" in finished.getMessage()
    assert "status=SUCCESSFUL" in finished.getMessage()
    assert "duration_ms=" in finished.getMessage()
    assert "duration_ms=None" not in finished.getMessage()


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
        result = add_numbers.enqueue(1, 1)
        call_command("db_worker", batch=True, no_startup_delay=True, verbosity=0)

    finished = _messages(caplog)[-1]
    assert f"task_id={result.id}" in finished.getMessage()
    assert "status=SUCCESSFUL" in finished.getMessage()


def test_failed_task_traceback_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    """The failure's traceback reaches the log, from Django's own task logger."""
    caplog.set_level(logging.INFO)
    explode.enqueue()

    tracebacks = [
        record
        for record in caplog.records
        if isinstance(record.exc_info, tuple) and record.exc_info[0] is RuntimeError
    ]
    assert tracebacks, "no record carried the RuntimeError traceback"


def test_task_arguments_are_never_logged(caplog: pytest.LogCaptureFixture) -> None:
    """Start and finish lines name the task, not its arguments, which may be secrets."""
    caplog.set_level(logging.INFO, logger=LOGGER)
    add_numbers.enqueue(123456789, 987654321)

    text = "\n".join(record.getMessage() for record in _messages(caplog))
    assert "123456789" not in text
    assert "987654321" not in text
