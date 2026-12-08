"""Tests for the shared export view: sign-in, format check and rate limit."""

import pytest
from django.core.cache import cache
from django.test import Client
from django.urls import reverse

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.services import runtime_settings
from core.services.export_limit import ExportRateLimitedError, count_export
from core.tests.support.exports import read_stream

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]

URL = "/leaderboards/export/"


def _client(user: object) -> Client:
    """Return a client signed in as ``user``."""
    client = Client()
    client.login(username=getattr(user, "username"), password=DEFAULT_PASSWORD)  # noqa: B009  # a User
    return client


def test_anonymous_is_sent_to_sign_in() -> None:
    """Exports need an account."""
    response = Client().get(URL)
    assert response.status_code == 302
    assert "/accounts/login/" in response["Location"]


def test_unknown_format_is_a_bad_request() -> None:
    """A format that does not exist answers 400 and costs nothing."""
    user = UserFactory.create()
    assert _client(user).get(URL, {"format": "xlsx"}).status_code == 400


def test_member_gets_csv_by_default() -> None:
    """With no data the export is still a valid file with a header."""
    response = _client(UserFactory.create()).get(URL)
    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/csv")
    assert read_stream(response).startswith("rank,team,")


def test_rate_limit_is_per_user_and_answers_429(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """After the maximum, a member is refused with Retry-After; others are not."""
    monkeypatch.setenv("EXPORT_MAX_PER_USER", "2")
    monkeypatch.setenv("EXPORT_WINDOW_MINUTES", "5")
    runtime_settings.invalidate_cache()
    first, second = _client(UserFactory.create()), _client(UserFactory.create())
    assert first.get(URL).status_code == 200
    assert first.get(URL).status_code == 200
    refused = first.get(URL)
    assert refused.status_code == 429
    assert refused["Retry-After"] == "300"
    assert second.get(URL).status_code == 200


def test_count_export_raises_after_the_maximum(monkeypatch: pytest.MonkeyPatch) -> None:
    """The service counts each call and refuses once the window is used up."""
    monkeypatch.setenv("EXPORT_MAX_PER_USER", "1")
    runtime_settings.invalidate_cache()
    cache.clear()
    count_export(7)
    with pytest.raises(ExportRateLimitedError):
        count_export(7)
    count_export(8)


def test_refused_requests_do_not_use_the_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """A bad format is rejected before it is counted."""
    monkeypatch.setenv("EXPORT_MAX_PER_USER", "1")
    runtime_settings.invalidate_cache()
    client = _client(UserFactory.create())
    assert client.get(URL, {"format": "bad"}).status_code == 400
    assert client.get(URL).status_code == 200


def test_urls_are_named() -> None:
    """The leaderboard export keeps the address the page links to."""
    assert reverse("stats:leaderboard-export") == URL
