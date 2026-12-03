"""A task defined only for tests of the task backend settings."""

from django.tasks import (  # ty: ignore[import-not-found]  # django-types has no django.tasks stubs
    task,
)


@task  # ty: ignore[dynamic-function-decorator-return]  # django.tasks is unstubbed
def add_numbers(left: int, right: int) -> int:
    """Return ``left + right``; enough to prove a task ran or was enqueued."""
    return left + right
