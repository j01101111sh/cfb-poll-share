"""Helpers for the task backends that tests run on.

django-types 0.24 ships no stubs for ``django.tasks`` (new in Django 6.0), so
the imports from it are suppressed here, once, rather than in every test.
"""

from typing import Any

from django.tasks import (  # ty: ignore[import-not-found]  # django-types has no django.tasks stubs
    task_backends,
)
from django.tasks.backends.dummy import (  # ty: ignore[import-not-found]  # django-types has no django.tasks stubs
    DummyBackend,
)
from django.tasks.backends.immediate import (  # ty: ignore[import-not-found]  # django-types has no django.tasks stubs
    ImmediateBackend,
)

IMMEDIATE_BACKEND = "django.tasks.backends.immediate.ImmediateBackend"
DUMMY_BACKEND = "django.tasks.backends.dummy.DummyBackend"


def default_backend() -> Any:  # noqa: ANN401  # django.tasks is untyped here
    """Return the backend that ``TASKS["default"]`` configures right now."""
    return task_backends["default"]


def is_immediate(backend: object) -> bool:
    """Return whether ``backend`` runs tasks as soon as they are enqueued."""
    return isinstance(backend, ImmediateBackend)


def dummy_results(backend: object) -> list[Any]:
    """Return the live list of results a ``DummyBackend`` has recorded.

    Raises:
        TypeError: If ``backend`` is not a ``DummyBackend``.
    """
    if not isinstance(backend, DummyBackend):
        msg = f"Expected DummyBackend, got {type(backend).__name__}."
        raise TypeError(msg)
    results: list[Any] = backend.results
    return results
