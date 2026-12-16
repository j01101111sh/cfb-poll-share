"""Middleware that logs one summary line for slow requests and 5xx responses."""

import logging
import time
from collections.abc import Callable

from django.conf import settings
from django.http import HttpRequest, HttpResponse

logger = logging.getLogger(__name__)

# Paths whose URL carries a one-time token. They are never logged here, so a
# token cannot reach the log through this middleware.
TOKEN_PATH_PREFIXES: tuple[str, ...] = ("/setup/", "/accounts/invite/")


def _now() -> float:
    """Return a monotonic clock reading in seconds (a seam for tests)."""
    return time.monotonic()


class RequestSummaryMiddleware:
    """Log method, path, status and duration when a request is slow or fails.

    With Gunicorn's access log off, a slow request that succeeds would leave
    nothing in the log. This logs one WARNING line only when the duration
    reaches ``SLOW_REQUEST_SECONDS`` or the status is 5xx. The request id comes
    from the console handler's filter. Health probes never get here (their
    middleware answers first) and token paths are skipped.
    """

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        """Wrap ``get_response``, the next layer of the middleware chain."""
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        """Time the request and log a summary line if it was slow or a 5xx."""
        started = _now()
        response = self.get_response(request)
        duration = _now() - started
        path = request.path
        if path.startswith(TOKEN_PATH_PREFIXES):
            return response
        slow = duration >= settings.SLOW_REQUEST_SECONDS
        if slow or response.status_code >= 500:
            logger.warning(
                "Request %s %s status=%d duration_ms=%d%s",
                request.method,
                path,
                response.status_code,
                round(duration * 1000),
                " slow=true" if slow else "",
            )
        return response
