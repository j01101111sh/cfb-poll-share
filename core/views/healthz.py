"""Liveness endpoint: is the web process up at all?"""

from django.http import HttpRequest, JsonResponse
from django.utils.cache import add_never_cache_headers
from django.views import View


class HealthzView(View):
    """Answer 200 whenever the process can serve a request.

    It deliberately touches nothing else, not even the database, so a slow or
    down dependency never gets a healthy web container restarted. Dependency
    checks belong to ``ReadyzView``.
    """

    def get(self, request: HttpRequest) -> JsonResponse:
        """Return ``{"status": "ok"}``."""
        response = JsonResponse({"status": "ok"})
        add_never_cache_headers(response)
        return response
