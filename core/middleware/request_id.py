"""Middleware that gives every request an id for its log lines."""

import secrets
from collections.abc import Callable

from django.http import HttpRequest, HttpResponse

from core.log.context import REQUEST_ID_META_KEY, reset_request_id, set_request_id

# Response header that carries the id, so a user can quote it in a bug report.
REQUEST_ID_HEADER = "X-Request-ID"


def new_request_id() -> str:
    """Return a fresh, random 16-character hex request id."""
    return secrets.token_hex(8)


class RequestIdMiddleware:
    """Set a new request id for the duration of each request.

    The id is always generated here; an incoming ``X-Request-ID`` header is
    ignored, so a client cannot forge or collide with another request's id.
    """

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        """Wrap ``get_response``, the next layer of the middleware chain."""
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        """Handle ``request`` with its own id and echo the id in the response."""
        request_id = new_request_id()
        # Django logs 4xx and 5xx responses after the middleware chain returns,
        # when the context id is already reset; the log filter reads this instead.
        request.META[REQUEST_ID_META_KEY] = request_id
        token = set_request_id(request_id)
        try:
            response = self.get_response(request)
        finally:
            reset_request_id(token)
        response[REQUEST_ID_HEADER] = request_id
        return response
