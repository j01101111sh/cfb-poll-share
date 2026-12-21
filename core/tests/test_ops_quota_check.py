"""Tests for the staff-only "Check quota now" action on the operations page."""

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from stats.models import QuotaSnapshot
from stats.services.cfbd_errors import CfbdNotConfiguredError

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]

URL = "/ops/quota/check/"


def _signed_in(**traits: bool) -> Client:
    """Return a client signed in as a new user with ``traits``."""
    client = Client()
    user = UserFactory.create(**traits)
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def test_url_name_resolves() -> None:
    """The route is reachable by name."""
    assert reverse("core:ops-quota-check") == URL


def test_anonymous_is_sent_to_sign_in() -> None:
    """Anonymous visitors cannot take a snapshot."""
    response = Client().post(URL)
    assert response.status_code == 302
    assert "login" in response["Location"]
    assert not QuotaSnapshot.objects.exists()


def test_member_gets_a_404() -> None:
    """Signed-in non-staff cannot take a snapshot."""
    response = _signed_in().post(URL)
    assert response.status_code == 404
    assert not QuotaSnapshot.objects.exists()


def test_get_is_not_allowed() -> None:
    """The action only answers POST, so a page view never calls CFBD."""
    assert _signed_in(staff=True).get(URL).status_code == 405


def test_staff_takes_a_snapshot(monkeypatch: pytest.MonkeyPatch) -> None:
    """Staff POST stores a manual snapshot and reports the counts."""
    snapshot = QuotaSnapshot(source=QuotaSnapshot.Source.MANUAL, used=12, limit=1000)

    def fake() -> QuotaSnapshot:
        """Store and return a snapshot without calling CFBD."""
        snapshot.taken_at = timezone.now()
        snapshot.save()
        return snapshot

    monkeypatch.setattr("stats.services.quota_monitor.check_quota_now", fake)
    response = _signed_in(staff=True).post(URL, follow=True)
    assert response.redirect_chain[-1][0] == reverse("core:ops-dashboard")
    assert "12 of 1000" in response.content.decode()
    assert QuotaSnapshot.objects.get().source == QuotaSnapshot.Source.MANUAL


def test_failure_is_reported_not_raised(monkeypatch: pytest.MonkeyPatch) -> None:
    """A missing key shows an error on the dashboard and stores nothing."""

    def fail() -> QuotaSnapshot:
        """Raise as the client does without a key."""
        raise CfbdNotConfiguredError("No CFBD API key is set")

    monkeypatch.setattr("stats.services.quota_monitor.check_quota_now", fail)
    response = _signed_in(staff=True).post(URL, follow=True)
    assert response.status_code == 200
    assert "The quota check failed" in response.content.decode()
    assert not QuotaSnapshot.objects.exists()
