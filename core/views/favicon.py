"""Serve ``/favicon.ico`` from the site root."""

from functools import cache
from pathlib import Path

from django.contrib.staticfiles import finders
from django.http import Http404, HttpRequest, HttpResponse
from django.views import View

FAVICON_STATIC_PATH = "icons/favicon.ico"


@cache
def _favicon_bytes() -> bytes:
    """Read the icon once; it only changes with a new release."""
    path = finders.find(FAVICON_STATIC_PATH)
    if not isinstance(path, str):
        raise Http404("favicon.ico is missing")
    return Path(path).read_bytes()


class FaviconView(View):
    """Answer the request browsers make for ``/favicon.ico`` whatever the page links.

    The page links an SVG, so most browsers never ask; the ones that do get the
    same ``.ico`` the page lists as its fallback, so there is no 404 in the logs.
    """

    def get(
        self, request: HttpRequest, *args: object, **kwargs: object
    ) -> HttpResponse:
        """Return the icon with a day of caching."""
        response = HttpResponse(_favicon_bytes(), content_type="image/x-icon")
        response["Cache-Control"] = "public, max-age=86400"
        return response
