from collections.abc import Callable
from datetime import datetime
from typing import Any, Concatenate, Literal, Protocol, overload

from django.db.models.enums import TextChoices

from .backends.base import BaseTaskBackend

DEFAULT_TASK_BACKEND_ALIAS: str
DEFAULT_TASK_PRIORITY: int
DEFAULT_TASK_QUEUE_NAME: str
TASK_MAX_PRIORITY: int
TASK_MIN_PRIORITY: int

class TaskResultStatus(TextChoices):
    READY = "READY"
    RUNNING = "RUNNING"
    FAILED = "FAILED"
    SUCCESSFUL = "SUCCESSFUL"

# Task, TaskResult and TaskContext are frozen dataclasses at runtime, so their
# fields are read-only properties here. That also lets ty infer that a
# ``Task[[], int]`` is a ``Task[[], object]``.
class Task[**P, T]:
    @property
    def func(self) -> Callable[..., T]: ...
    @property
    def priority(self) -> int: ...
    @property
    def backend(self) -> str: ...
    @property
    def queue_name(self) -> str: ...
    @property
    def run_after(self) -> datetime | None: ...
    @property
    def takes_context(self) -> bool: ...
    def __init__(
        self,
        *,
        func: Callable[..., T],
        priority: int = ...,
        backend: str = ...,
        queue_name: str = ...,
        run_after: datetime | None = ...,
        takes_context: bool = ...,
    ) -> None: ...
    @property
    def name(self) -> str: ...
    @property
    def module_path(self) -> str: ...
    def using(
        self,
        *,
        priority: int | None = ...,
        queue_name: str | None = ...,
        run_after: datetime | None = ...,
        backend: str | None = ...,
    ) -> Task[P, T]: ...
    def enqueue(self, *args: P.args, **kwargs: P.kwargs) -> TaskResult[P, T]: ...
    async def aenqueue(self, *args: P.args, **kwargs: P.kwargs) -> TaskResult[P, T]: ...
    def get_result(self, result_id: str) -> TaskResult[P, T]: ...
    async def aget_result(self, result_id: str) -> TaskResult[P, T]: ...
    # A task that takes context is called with the context first, so these
    # are only typed for tasks that do not.
    def call(self, *args: P.args, **kwargs: P.kwargs) -> T: ...
    async def acall(self, *args: P.args, **kwargs: P.kwargs) -> T: ...
    def get_backend(self) -> BaseTaskBackend: ...

class _TaskDecorator(Protocol):
    def __call__[**P, T](self, function: Callable[P, T], /) -> Task[P, T]: ...

class _ContextTaskDecorator(Protocol):
    def __call__[**P, T](
        self, function: Callable[Concatenate[TaskContext, P], T], /
    ) -> Task[P, T]: ...

@overload
def task[**P, T](function: Callable[P, T], /) -> Task[P, T]: ...
@overload
def task(
    *,
    priority: int = ...,
    queue_name: str = ...,
    backend: str = ...,
    takes_context: Literal[False] = ...,
    **kwargs: object,
) -> _TaskDecorator: ...
@overload
def task(
    *,
    priority: int = ...,
    queue_name: str = ...,
    backend: str = ...,
    takes_context: Literal[True],
    **kwargs: object,
) -> _ContextTaskDecorator: ...

class TaskError:
    @property
    def exception_class_path(self) -> str: ...
    @property
    def traceback(self) -> str: ...
    def __init__(self, *, exception_class_path: str, traceback: str) -> None: ...
    @property
    def exception_class(self) -> type[BaseException]: ...

class TaskResult[**P, T]:
    @property
    def task(self) -> Task[P, T]: ...
    @property
    def id(self) -> str: ...
    @property
    def status(self) -> TaskResultStatus: ...
    @property
    def enqueued_at(self) -> datetime | None: ...
    @property
    def started_at(self) -> datetime | None: ...
    @property
    def finished_at(self) -> datetime | None: ...
    @property
    def last_attempted_at(self) -> datetime | None: ...
    @property
    def args(self) -> list[Any]: ...
    @property
    def kwargs(self) -> dict[str, Any]: ...
    @property
    def backend(self) -> str: ...
    @property
    def errors(self) -> list[TaskError]: ...
    @property
    def worker_ids(self) -> list[str]: ...
    def __init__(
        self,
        *,
        task: Task[P, T],
        id: str,
        status: TaskResultStatus,
        enqueued_at: datetime | None,
        started_at: datetime | None,
        finished_at: datetime | None,
        last_attempted_at: datetime | None,
        args: list[Any],
        kwargs: dict[str, Any],
        backend: str,
        errors: list[TaskError],
        worker_ids: list[str],
    ) -> None: ...
    @property
    def return_value(self) -> T: ...
    @property
    def is_finished(self) -> bool: ...
    @property
    def attempts(self) -> int: ...
    def refresh(self) -> None: ...
    async def arefresh(self) -> None: ...

class TaskContext:
    @property
    def task_result(self) -> TaskResult[..., Any]: ...
    def __init__(self, *, task_result: TaskResult[..., Any]) -> None: ...
    @property
    def attempt(self) -> int: ...
