"""Show times in the member's own time zone, or else the site's."""

import logging
from collections.abc import Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.conf import settings
from django.db import DatabaseError
from django.http import HttpRequest, HttpResponse
from django.utils import timezone

from core.services import runtime_settings

logger = logging.getLogger(__name__)


class UserTimeZoneMiddleware:
    """Activate a display time zone for the length of each request.

    A member's own ``time_zone`` wins. Visitors, and members who left it empty,
    get the ``SITE_TIME_ZONE`` runtime setting. Only templates and forms are
    affected. Datetimes stay aware UTC in the database and in code; Django
    converts them when rendering.
    """

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        """Wrap ``get_response``, the next layer of the middleware chain."""
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        """Activate the zone, run the request, then restore the default."""
        timezone.activate(_display_zone(request))
        try:
            return self.get_response(request)
        finally:
            timezone.deactivate()


def _display_zone(request: HttpRequest) -> ZoneInfo:
    """Return the zone to render this request's times in."""
    user = request.user
    zone_name = getattr(user, "time_zone", "") if user.is_authenticated else ""
    if zone_name:
        try:
            return ZoneInfo(zone_name)
        except ZoneInfoNotFoundError:
            # The tz database changed under a stored name; use the site's zone.
            logger.warning("Unknown time zone for user_id=%s", user.pk)
    try:
        return ZoneInfo(runtime_settings.get_str("SITE_TIME_ZONE"))
    except DatabaseError:
        # Pages such as the error page must still render when the database is down.
        logger.warning("Could not read SITE_TIME_ZONE", exc_info=True)
        return ZoneInfo(settings.LOG_TIME_ZONE)
