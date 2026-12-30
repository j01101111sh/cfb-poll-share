"""Give each task its own django-zeal scope, as each request has.

Imported only when zeal is installed, which is never in production.
"""

from contextvars import ContextVar, Token

from django.tasks.signals import task_finished, task_started
from zeal import setup, teardown

_tokens: ContextVar[tuple[Token[object] | None, ...]] = ContextVar(
    "zeal_task_tokens", default=()
)


def start_task_scope(sender: object, **kwargs: object) -> None:
    """Start watching the queries of the task that is about to run."""
    _tokens.set((*_tokens.get(), setup()))


def end_task_scope(sender: object, **kwargs: object) -> None:
    """Restore the scope the task started in, if this module opened one."""
    tokens = _tokens.get()
    if tokens:
        _tokens.set(tokens[:-1])
        teardown(tokens[-1])


def connect_task_signals() -> None:
    """Open and close a scope around every task."""
    task_started.connect(start_task_scope, dispatch_uid="core.zeal_task_start")
    task_finished.connect(end_task_scope, dispatch_uid="core.zeal_task_finish")
