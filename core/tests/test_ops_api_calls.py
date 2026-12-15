"""Tests for the staff list and detail pages of logged CFBD API calls."""

import json
from datetime import UTC, datetime
from html import unescape

import pytest
from django.test import Client
from django.urls import reverse

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from stats.models import ApiCallLog
from stats.services import raw_archive
from stats.tests.factories import (
    ApiCallLogFactory,
    RawBodyFactory,
    RawResponseFactory,
    SyncRunFactory,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]

LIST_URL = "/ops/api-calls/"


def _staff(client: Client) -> Client:
    """Sign ``client`` in as staff and return it."""
    user = UserFactory.create(staff=True)
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def _archived_call() -> ApiCallLog:
    """Return a successful call whose response is archived."""
    call = ApiCallLogFactory.create()
    RawResponseFactory.create(
        call=call, body=RawBodyFactory.create(payload=json.dumps({"a": [1]}).encode())
    )
    return call


def _failed_call(**extra: object) -> ApiCallLog:
    """Return an HTTP 400 call, which has no archived response."""
    return ApiCallLogFactory.create(
        endpoint="/game/box/advanced",
        params={"gameId": 7},
        status_code=400,
        outcome=ApiCallLog.Outcome.HTTP_ERROR,
        error="HTTP 400: gameId is not valid",
        **extra,
    )


def _all_urls(call: ApiCallLog) -> list[str]:
    """Return the list, detail and download URLs."""
    return [
        LIST_URL,
        reverse("core:ops-api-call", args=[call.pk]),
        reverse("core:ops-api-call-body", args=[call.pk]),
    ]


def test_pages_are_invisible_to_anonymous_and_regular_users(client: Client) -> None:
    """Anonymous visitors go to login; non-staff users get 404 everywhere."""
    call = _archived_call()
    for url in _all_urls(call):
        response = client.get(url)
        assert response.status_code == 302, url
        assert response["Location"].startswith(reverse("accounts:login")), url
    user = UserFactory.create()
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    for url in _all_urls(call):
        assert client.get(url).status_code == 404


def test_staff_see_every_page(client: Client) -> None:
    """Staff can open the list, the detail and the download."""
    call = _archived_call()
    staff = _staff(client)
    for url in _all_urls(call):
        assert staff.get(url).status_code == 200


def test_list_shows_calls_with_links(client: Client) -> None:
    """Each call is a row linking to its detail page and its run."""
    run = SyncRunFactory.create()
    call = _failed_call(sync_run=run)
    html = _staff(client).get(LIST_URL).content.decode()
    assert reverse("core:ops-api-call", args=[call.pk]) in html
    assert reverse("core:ops-sync-run", args=[run.pk]) in html
    assert "gameId=7" in html


def test_list_filters(client: Client) -> None:
    """Endpoint, outcome, season, run and date filters each narrow the list."""
    run = SyncRunFactory.create()
    ok = ApiCallLogFactory.create(
        params={"year": 2025},
        sync_run=run,
        requested_at=datetime(2026, 1, 5, tzinfo=UTC),
    )
    bad = _failed_call(requested_at=datetime(2026, 1, 1, tzinfo=UTC))
    staff = _staff(client)

    def pks(query: str) -> set[str]:
        """Return the detail links present for a filter query string."""
        html = staff.get(f"{LIST_URL}?{query}").content.decode()
        return {
            str(c.pk)
            for c in (ok, bad)
            if reverse("core:ops-api-call", args=[c.pk]) in html
        }

    assert pks("") == {str(ok.pk), str(bad.pk)}
    assert pks("endpoint=box") == {str(bad.pk)}
    assert pks("outcome=failed") == {str(bad.pk)}
    assert pks("outcome=ok") == {str(ok.pk)}
    assert pks("season=2025") == {str(ok.pk)}
    assert pks(f"sync_run={run.pk}") == {str(ok.pk)}
    assert pks("date_from=2026-01-05&date_to=2026-01-05") == {str(ok.pk)}
    assert pks("date_to=2026-01-04") == {str(bad.pk)}


def test_invalid_filter_shows_errors_and_no_rows(client: Client) -> None:
    """A bad value reports the error instead of listing everything."""
    _failed_call()
    html = _staff(client).get(f"{LIST_URL}?season=abc").content.decode()
    assert "Enter a whole number" in html
    assert "0 calls found" in html


def test_list_is_paged(client: Client) -> None:
    """More than one page of calls gets pagination links."""
    ApiCallLogFactory.create_batch(55)
    html = _staff(client).get(LIST_URL).content.decode()
    assert "Page 1 of 2" in html


def test_detail_pretty_prints_and_offers_download(client: Client) -> None:
    """An archived call shows its indented body and a download link."""
    call = _archived_call()
    html = unescape(
        _staff(client)
        .get(reverse("core:ops-api-call", args=[call.pk]))
        .content.decode()
    )
    assert '"a": [\n    1\n  ]' in html
    assert reverse("core:ops-api-call-body", args=[call.pk]) in html


def test_detail_of_failed_call_shows_error_and_no_body(client: Client) -> None:
    """A failed call shows its error and says no response was kept."""
    call = _failed_call()
    html = _staff(client).get(reverse("core:ops-api-call", args=[call.pk])).content
    assert b"gameId is not valid" in html
    assert b"No response body was kept" in html


def test_detail_of_failed_call_shows_the_stored_error_body(client: Client) -> None:
    """A failed call with an archived body shows it escaped, and offers a text download."""
    call = _failed_call()
    raw_archive.record_failure(
        call, call.params, b"<b>gameId</b> is not valid", "text/html"
    )
    staff = _staff(client)
    html = staff.get(reverse("core:ops-api-call", args=[call.pk])).content.decode()
    assert "&lt;b&gt;gameId&lt;/b&gt; is not valid" in html
    assert "never used as data" in html
    assert "<b>gameId</b>" not in html
    download = staff.get(reverse("core:ops-api-call-body", args=[call.pk]))
    assert download["Content-Type"] == "text/plain"
    assert download["Content-Disposition"].endswith('.txt"')
    assert download.content == b"<b>gameId</b> is not valid"


def test_detail_of_pruned_call_explains_retention(client: Client) -> None:
    """A successful call whose body was pruned says so instead of blaming failure."""
    call = ApiCallLogFactory.create()
    html = _staff(client).get(reverse("core:ops-api-call", args=[call.pk])).content
    assert b"no longer in the archive" in html


def test_detail_without_a_run_has_no_run_link(client: Client) -> None:
    """A call from no sync run still renders."""
    call = _failed_call()
    html = _staff(client).get(reverse("core:ops-api-call", args=[call.pk])).content
    assert b"Back to the sync run" not in html


def test_download_returns_the_stored_json(client: Client) -> None:
    """The download is the whole body as an attachment."""
    call = _archived_call()
    response = _staff(client).get(reverse("core:ops-api-call-body", args=[call.pk]))
    assert response["Content-Type"] == "application/json"
    assert "attachment" in response["Content-Disposition"]
    assert json.loads(response.content) == {"a": [1]}


def test_download_without_a_body_is_404(client: Client) -> None:
    """A call with no archived body cannot be downloaded."""
    call = _failed_call()
    url = reverse("core:ops-api-call-body", args=[call.pk])
    assert _staff(client).get(url).status_code == 404


def test_unknown_call_is_404(client: Client) -> None:
    """An id that does not exist is a 404."""
    assert _staff(client).get("/ops/api-calls/999999/").status_code == 404


def test_dashboard_links_to_the_list(client: Client) -> None:
    """The operations page links to the API call list."""
    html = _staff(client).get("/ops/").content.decode()
    assert LIST_URL in html
