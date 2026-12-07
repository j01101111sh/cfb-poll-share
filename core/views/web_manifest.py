"""Serve the web app manifest."""

import json

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.views import View

from core.services.web_manifest import build_web_manifest


class WebManifestView(View):
    """Return ``site.webmanifest`` with the name from the ``SITE_NAME`` setting."""

    def get(
        self, request: HttpRequest, *args: object, **kwargs: object
    ) -> HttpResponse:
        """Render the manifest as JSON with the manifest content type."""
        manifest = build_web_manifest(settings.SITE_NAME, start_url="/")
        return HttpResponse(
            json.dumps(manifest), content_type="application/manifest+json"
        )
