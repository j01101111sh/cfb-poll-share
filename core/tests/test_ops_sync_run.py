"""Tests for the staff pages that show a sync run's API calls and responses."""

import json
from html import unescape

import pytest
from django.test import Client
from django.urls import reverse

from accounts.models import Notification
from accounts.models.notification_kind import NotificationKind
from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from stats.models import ApiCallLog, RawResponse, SyncRun
from stats.services import api_call_preview, sync_orchestrator
from stats.tests.factories import (
    ApiCallLogFactory,
    RawBodyFactory,
    RawResponseFactory,
    SyncRunFactory,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]


def _staff(client: Client) -> Client:
    """Sign ``client`` in as staff and return it."""
    user = UserFactory.create(staff=True)
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def _run_with_calls() -> tuple[SyncRun, ApiCallLog, ApiCallLog]:
    """Return a failed run with one archived call and one HTTP 400."""
    run = SyncRunFactory.create(
        status=SyncRun.Status.FAILED,
        error="CfbdRequestError: CFBD /game/box/advanced: HTTP 400",
        failed_resource="game_efficiency",
    )
    ok = ApiCallLogFactory.create(sync_run=run)
    RawResponseFactory.create(
        call=ok,
        body=RawBodyFactory.create(payload=json.dumps({"teams": [1, 2]}).encode()),
    )
    bad = ApiCallLogFactory.create(
        sync_run=run,
        endpoint="/game/box/advanced",
        params={"gameId": 7},
        status_code=400,
        outcome=ApiCallLog.Outcome.HTTP_ERROR,
        error="HTTP 400: gameId is not valid",
    )
    return run, ok, bad


def _urls(run: SyncRun, call: ApiCallLog) -> list[str]:
    """Return the run page URL and the call page URL."""
    return [
        reverse("core:ops-sync-run", args=[run.pk]),
        reverse("core:ops-sync-call", args=[run.pk, call.pk]),
    ]


def test_pages_are_invisible_to_anonymous_and_regular_users(client: Client) -> None:
    """Anonymous visitors go to login; non-staff users get 404 on both pages."""
    run, ok, _ = _run_with_calls()
    for url in _urls(run, ok):
        response = client.get(url)
        assert response.status_code == 302, url
        assert response["Location"].startswith(reverse("accounts:login")), url
    user = UserFactory.create()
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    for url in _urls(run, ok):
        assert client.get(url).status_code == 404


def test_run_page_lists_calls_and_error(client: Client) -> None:
    """Staff see the run's error and a row per call with a link to each."""
    run, ok, bad = _run_with_calls()
    html = _staff(client).get(_urls(run, ok)[0]).content.decode()
    assert "HTTP 400" in html
    assert "game_efficiency" in html
    assert "gameId=7" in html
    assert "gameId is not valid" in html
    for call in (ok, bad):
        assert _urls(run, call)[1] in html


def test_run_page_for_a_run_without_calls(client: Client) -> None:
    """A run with no logged calls shows the empty state instead of failing."""
    run = SyncRunFactory.create()
    html = _staff(client).get(reverse("core:ops-sync-run", args=[run.pk])).content
    assert b"No API calls" in html


def test_unknown_run_is_404(client: Client) -> None:
    """A run id that does not exist is a 404."""
    assert _staff(client).get("/ops/sync/runs/999999/").status_code == 404


def test_call_page_pretty_prints_the_archived_response(client: Client) -> None:
    """The stored body is decoded and indented."""
    run, ok, _ = _run_with_calls()
    html = unescape(_staff(client).get(_urls(run, ok)[1]).content.decode())
    assert '"teams": [\n    1,\n    2\n  ]' in html


def test_call_page_without_an_archived_response(client: Client) -> None:
    """A failed call has no body, and says so next to its error text."""
    run, _, bad = _run_with_calls()
    html = _staff(client).get(_urls(run, bad)[1]).content.decode()
    assert "No response body was kept" in html
    assert "gameId is not valid" in html


def test_call_page_is_scoped_to_its_run(client: Client) -> None:
    """A call opened under a different run's URL is a 404."""
    _, ok, _ = _run_with_calls()
    other = SyncRunFactory.create()
    url = reverse("core:ops-sync-call", args=[other.pk, ok.pk])
    assert _staff(client).get(url).status_code == 404


def test_dashboard_runs_table_links_each_run(client: Client) -> None:
    """The dashboard's run rows link to the run page."""
    run = SyncRunFactory.create()
    html = _staff(client).get("/ops/").content.decode()
    assert reverse("core:ops-sync-run", args=[run.pk]) in html


def test_failed_run_notification_links_to_the_run_page() -> None:
    """The failure alert points at the run's calls, not the dashboard."""
    UserFactory.create(staff=True)
    run = SyncRunFactory.create(status=SyncRun.Status.FAILED, error="boom")
    sync_orchestrator._alert_failed(run)  # exercising the alert directly
    note = Notification.objects.get(kind=NotificationKind.SYNC_FAILED)
    assert note.link == reverse("core:ops-sync-run", args=[run.pk])


def test_preview_truncates_long_bodies() -> None:
    """A body over the limit is cut and reports its full size."""
    response = RawResponseFactory.create(
        body=RawBodyFactory.create(payload=json.dumps(list(range(500))).encode())
    )
    preview = api_call_preview.preview_body(response, limit=100)
    assert preview.truncated
    assert len(preview.text) == 100
    assert preview.total_chars > 100


def test_preview_shows_a_non_json_body_as_text() -> None:
    """A body that is not JSON is decoded rather than raising."""
    response = RawResponseFactory.create(body=RawBodyFactory.create(payload=b"<oops>"))
    assert api_call_preview.preview_body(response).text == "<oops>"
    assert RawResponse.objects.count() == 1


def test_format_params() -> None:
    """Params list sorted ``key=value`` pairs, with a dash for none."""
    assert api_call_preview.format_params({"year": 2025, "week": 3}) == (
        "week=3, year=2025"
    )
    assert api_call_preview.format_params({}) == "—"


def test_running_run_page_shows_live_calls_and_expected_total(client: Client) -> None:
    """A running run shows calls made so far over the expected total (#728)."""
    run = SyncRunFactory.create(status=SyncRun.Status.RUNNING, calls_used=0)
    ApiCallLogFactory.create_batch(2, sync_run=run)
    html = (
        _staff(client).get(reverse("core:ops-sync-run", args=[run.pk])).content.decode()
    )
    assert "2 of about" in html
    assert "expected" in html
