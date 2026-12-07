"""Send every page to the setup screen until the first admin exists."""

from collections.abc import Callable

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect

from accounts.services.first_admin import setup_required
from accounts.services.setup_token import SETUP_PATH

# Site-icon URLs the setup page itself links to; redirecting them would hand the
# browser an HTML page where it expects an image or JSON.
SETUP_EXEMPT_PATHS: frozenset[str] = frozenset({"/favicon.ico", "/site.webmanifest"})


class SetupRedirectMiddleware:
    """Redirect to ``/setup/`` while the site has no admin.

    Health probes are answered earlier in the chain and static files by
    WhiteNoise, so neither reaches this layer.
    """

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        """Wrap ``get_response``, the next layer of the middleware chain."""
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        """Redirect to the setup screen, or pass the request on."""
        exempt = (
            request.path_info == SETUP_PATH or request.path_info in SETUP_EXEMPT_PATHS
        )
        if not exempt and setup_required():
            return redirect(SETUP_PATH)
        return self.get_response(request)
