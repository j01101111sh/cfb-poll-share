"""Module-level tasks for tests (Django only accepts module-level task functions)."""

from django.tasks import task


@task()
def noop() -> None:
    """Do nothing."""


@task()
def other_noop() -> None:
    """Do nothing, as a second distinct task."""


@task()
def add(left: int, right: int) -> int:
    """Return the sum of two numbers."""
    return left + right


@task()
def explode() -> None:
    """Raise, so tests can watch a task fail.

    Raises:
        RuntimeError: Always.
    """
    raise RuntimeError("boom")
