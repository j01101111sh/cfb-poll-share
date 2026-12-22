"""Tests that a member's time zone is applied while their request runs."""

from datetime import UTC, datetime, timedelta

import pytest
from django.contrib.auth.models import AnonymousUser
from django.http import HttpRequest, HttpResponse
from django.test import RequestFactory
from django.utils import timezone

from accounts.middleware.user_time_zone import UserTimeZoneMiddleware
from accounts.models import User
from accounts.tests.factories import UserFactory
from config.env import env
from core.models import SiteSetting
from core.services.runtime_settings import invalidate_cache

pytestmark = pytest.mark.django_db


def _zone_during(user: User | AnonymousUser) -> str:
    """Run the middleware for ``user`` and return the zone active inside it."""
    seen: list[str] = []

    def view(request: HttpRequest) -> HttpResponse:
        """Record the active zone."""
        seen.append(str(timezone.get_current_timezone()))
        return HttpResponse()

    request = RequestFactory().get("/")
    request.user = user
    UserTimeZoneMiddleware(view)(request)
    return seen[0]


def test_member_zone_is_active_during_the_request() -> None:
    """The member's zone applies inside and is reset after."""
    zone = _zone_during(UserFactory.create(time_zone="America/Chicago"))
    assert zone == "America/Chicago"
    assert str(timezone.get_current_timezone()) == "UTC"


def test_anonymous_gets_the_default_zone() -> None:
    """Visitors who are not signed in see Eastern time out of the box."""
    assert _zone_during(AnonymousUser()) == "America/New_York"


@pytest.mark.parametrize("anonymous", [True, False])
def test_saved_site_zone_applies_without_a_member_zone(anonymous: bool) -> None:
    """Visitors, and members who chose no zone, follow the site setting."""
    SiteSetting.objects.create(key="SITE_TIME_ZONE", value="Europe/Paris")
    invalidate_cache()
    user = AnonymousUser() if anonymous else UserFactory.create()
    assert _zone_during(user) == "Europe/Paris"


def test_member_zone_beats_the_site_zone() -> None:
    """A chosen zone wins, including UTC."""
    SiteSetting.objects.create(key="SITE_TIME_ZONE", value="Europe/Paris")
    invalidate_cache()
    assert _zone_during(UserFactory.create(time_zone="UTC")) == "UTC"


def test_environment_sets_the_site_zone(monkeypatch: pytest.MonkeyPatch) -> None:
    """``SITE_TIME_ZONE`` in the environment wins over the saved row."""
    SiteSetting.objects.create(key="SITE_TIME_ZONE", value="Europe/Paris")
    invalidate_cache()
    monkeypatch.setitem(env._environ, "SITE_TIME_ZONE", "Asia/Tokyo")
    assert _zone_during(AnonymousUser()) == "Asia/Tokyo"


def test_unknown_stored_zone_falls_back_to_the_site_zone() -> None:
    """A stale zone name never breaks the request."""
    user = UserFactory.create()
    user.time_zone = "Gone/Away"
    assert _zone_during(user) == "America/New_York"


def test_stored_datetimes_stay_utc() -> None:
    """Converting for display leaves the aware UTC value unchanged."""
    moment = datetime(2026, 9, 5, 23, 0, tzinfo=UTC)
    with timezone.override("America/Chicago"):
        local = timezone.localtime(moment)
    assert local.hour == 18
    assert local == moment
    assert moment.utcoffset() == timedelta(0)
