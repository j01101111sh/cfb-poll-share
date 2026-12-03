"""Show times in the signed-in member's own time zone."""

import logging
from collections.abc import Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.http import HttpRequest, HttpResponse
from django.utils import timezone

logger = logging.getLogger(__name__)


class UserTimeZoneMiddleware:
    """Activate the member's ``time_zone`` for the length of each request.

    Only templates and forms are affected. Datetimes stay aware UTC in the
    database and in code; Django converts them when rendering.
    """

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        """Wrap ``get_response``, the next layer of the middleware chain."""
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        """Activate the zone, run the request, then restore the default."""
        user = request.user
        zone_name = getattr(user, "time_zone", "") if user.is_authenticated else ""
        if zone_name:
            try:
                timezone.activate(ZoneInfo(zone_name))
            except ZoneInfoNotFoundError:
                # The tz database changed under a stored name; fall back to UTC.
                logger.warning("Unknown time zone for user_id=%s", user.pk)
        try:
            return self.get_response(request)
        finally:
            timezone.deactivate()
