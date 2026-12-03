"""Middleware that answers the health endpoints before anything else runs."""

from collections.abc import Callable

from django.http import HttpRequest, HttpResponse

from core.health_paths import HEALTHZ_PATH, READYZ_PATH
from core.views.healthz import HealthzView
from core.views.readyz import ReadyzView


class HealthCheckMiddleware:
    """Serve ``/healthz`` and ``/readyz`` without the rest of the stack.

    Docker's ``HEALTHCHECK`` and Compose probe ``localhost``, which is usually
    not in ``ALLOWED_HOSTS``, and later layers (HTTPS redirects, sessions,
    auth, rate limits) have no business with a probe. Answering here, right
    after the request id is set, skips all of them. Being outside the URLconf
    also means no future login-required or rate-limit rule can catch them.
    """

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        """Wrap ``get_response``, the next layer of the middleware chain."""
        self.get_response = get_response
        self.views: dict[str, Callable[..., HttpResponse]] = {
            HEALTHZ_PATH: HealthzView.as_view(),
            READYZ_PATH: ReadyzView.as_view(),
        }

    def __call__(self, request: HttpRequest) -> HttpResponse:
        """Answer a health probe directly, or pass any other request on."""
        view = self.views.get(request.path_info)
        if view is None:
            return self.get_response(request)
        return view(request)
