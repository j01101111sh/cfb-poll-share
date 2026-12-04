"""Serve a downloaded team logo from local storage."""

from django.http import FileResponse, Http404, HttpRequest
from django.shortcuts import get_object_or_404
from django.views import View

from stats.models import Team
from stats.services.team_logos import logo_file

# Logos change rarely and are keyed by team id, so a day of caching is safe.
CACHE_SECONDS = 86400


class TeamLogoView(View):
    """Return the logo image for one team, or 404 if none was downloaded.

    Logos are public team marks, so no sign-in is needed.
    """

    def get(self, request: HttpRequest, cfbd_id: int) -> FileResponse:
        """Stream the logo file with caching headers."""
        team = get_object_or_404(Team, cfbd_id=cfbd_id)
        logo = logo_file(team)
        if logo is None:
            raise Http404("No logo for this team")
        response = FileResponse(logo.path.open("rb"), content_type=logo.content_type)
        response["Cache-Control"] = f"public, max-age={CACHE_SECONDS}"
        return response
