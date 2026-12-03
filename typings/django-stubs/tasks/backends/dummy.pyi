from typing import Any

from django.tasks.backends.base import BaseTaskBackend
from django.tasks.base import TaskResult

class DummyBackend(BaseTaskBackend):
    results: list[TaskResult[..., Any]]
    def clear(self) -> None: ...
