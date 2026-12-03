"""The request id of the work in progress, shared with log records.

A ``ContextVar`` keeps the id per thread and per asyncio task, so concurrent
requests never see each other's ids.
"""

from contextvars import ContextVar, Token

# Shown on log lines emitted outside a request, such as startup or a worker.
NO_REQUEST_ID = "-"

# Where the middleware also stores the id, in ``request.META`` (the WSGI or ASGI
# environ). Dotted lower-case names are the convention for extension keys there.
REQUEST_ID_META_KEY = "core.request_id"

_request_id: ContextVar[str] = ContextVar("request_id", default=NO_REQUEST_ID)


def get_request_id() -> str:
    """Return the current request id, or ``NO_REQUEST_ID`` outside a request."""
    return _request_id.get()


def set_request_id(request_id: str) -> Token[str]:
    """Make ``request_id`` current and return a token that undoes it."""
    return _request_id.set(request_id)


def reset_request_id(token: Token[str]) -> None:
    """Restore the request id that was current before ``set_request_id``."""
    _request_id.reset(token)
