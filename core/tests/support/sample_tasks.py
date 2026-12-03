"""Module-level tasks for tests (Django only accepts module-level task functions)."""

from django.tasks import task


@task
def add_numbers(left: int, right: int) -> int:
    """Return ``left + right``; enough to prove a task ran or was enqueued."""
    return left + right


@task()
def noop() -> None:
    """Do nothing; a recurring job for scheduler tests."""


@task()
def other_noop() -> None:
    """Do nothing, as a second distinct recurring job."""


@task()
def explode() -> None:
    """Raise, so tests can watch a task fail.

    Raises:
        RuntimeError: Always.
    """
    raise RuntimeError("boom")
