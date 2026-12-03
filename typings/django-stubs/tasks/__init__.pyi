from . import signals as signals
from .backends.base import BaseTaskBackend
from .base import DEFAULT_TASK_BACKEND_ALIAS as DEFAULT_TASK_BACKEND_ALIAS
from .base import DEFAULT_TASK_QUEUE_NAME as DEFAULT_TASK_QUEUE_NAME
from .base import Task as Task
from .base import TaskContext as TaskContext
from .base import TaskResult as TaskResult
from .base import TaskResultStatus as TaskResultStatus
from .base import task as task

# A BaseConnectionHandler at runtime. django-types types that class for
# database connections only, so only the parts used here are declared.
class TaskBackendHandler:
    def __getitem__(self, alias: str) -> BaseTaskBackend: ...
    def all(self, initialized_only: bool = ...) -> list[BaseTaskBackend]: ...

task_backends: TaskBackendHandler
# A ConnectionProxy at runtime, which forwards to the default backend.
default_task_backend: BaseTaskBackend
