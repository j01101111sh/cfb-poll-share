from abc import ABCMeta
from typing import Any

from django.core.checks import CheckMessage
from django.tasks.base import Task, TaskResult

class BaseTaskBackend(metaclass=ABCMeta):
    task_class: type[Task[..., Any]]
    supports_defer: bool
    supports_async_task: bool
    supports_get_result: bool
    supports_priority: bool
    alias: str
    queues: set[str]
    options: dict[str, Any]
    def __init__(self, alias: str, params: dict[str, Any]) -> None: ...
    def validate_task(self, task: Task[..., Any]) -> None: ...
    def enqueue(
        self, task: Task[..., Any], args: list[Any], kwargs: dict[str, Any]
    ) -> TaskResult[..., Any]: ...
    async def aenqueue(
        self, task: Task[..., Any], args: list[Any], kwargs: dict[str, Any]
    ) -> TaskResult[..., Any]: ...
    def get_result(self, result_id: str) -> TaskResult[..., Any]: ...
    async def aget_result(self, result_id: str) -> TaskResult[..., Any]: ...
    def check(self, **kwargs: object) -> list[CheckMessage]: ...
