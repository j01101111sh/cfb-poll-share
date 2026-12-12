"""Middleware that returns 404 for pages of a feature an admin switched off."""

import logging
from collections.abc import Callable
from typing import Any

from django.http import Http404, HttpRequest, HttpResponse

from core.services import features

logger = logging.getLogger(__name__)


class FeatureGateMiddleware:
    """Hide the URLs of every switched-off feature (see ``core.services.features``).

    It runs once the URL is resolved, so only requests for a gated URL read the
    setting. A page that is off looks exactly like one that does not exist.
    """

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        """Wrap ``get_response``, the next layer of the middleware chain."""
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        """Pass the request on; the gate itself runs in ``process_view``."""
        return self.get_response(request)

    def process_view(
        self,
        request: HttpRequest,
        view_func: Callable[..., HttpResponse],
        view_args: tuple[Any, ...],
        view_kwargs: dict[str, Any],
    ) -> None:
        """Raise 404 when the matched URL belongs to a feature that is off."""
        match = request.resolver_match
        if match is None or match.url_name is None:
            return
        feature = features.feature_for_url(match.app_name, match.url_name)
        if feature is not None and not features.is_enabled(feature.name):
            logger.debug("Blocked %s: feature %s is off", request.path, feature.name)
            raise Http404("This feature is switched off.")
