"""Tests for the raw response archive: writing, dedupe, retention and reading."""

import gzip
import json
import secrets
from datetime import UTC, datetime, timedelta
from io import StringIO

import httpx
import pytest
from django.core.management import call_command
from django.db import transaction
from django.utils import timezone

from stats.models import ApiCallLog, RawBody, RawResponse
from stats.services import raw_archive
from stats.services.cfbd_client import CfbdClient
from stats.services.raw_archive import ArchiveClient, ArchiveMissError, params_hash
from stats.tasks.prune_raw_archive import prune_raw_archive
from stats.tests.factories import (
    ApiCallLogFactory,
    RawBodyFactory,
    RawResponseFactory,
)

pytestmark = pytest.mark.django_db

T0 = datetime(2026, 12, 1, tzinfo=UTC)


def _client(*bodies: object) -> CfbdClient:
    """Return a client whose transport serves ``bodies`` in order, one per call."""
    queue = [json.dumps(body).encode() for body in bodies]
    return CfbdClient(
        api_key="test-key-0123456789",
        base_url="https://cfbd.test",
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, content=queue.pop(0))
        ),
        sleep=lambda _: None,
    )


def _archive(
    endpoint: str, season: int | None, at: datetime, *, body: RawBody | None = None
) -> RawResponse:
    """Create an archived response for ``endpoint`` fetched at ``at``."""
    params = {"year": season} if season is not None else {}
    return RawResponseFactory.create(
        call=ApiCallLogFactory.create(
            endpoint=endpoint, params=params, requested_at=at
        ),
        endpoint=endpoint,
        params_hash=params_hash(params),
        season=season,
        fetched_at=at,
        **({"body": body} if body is not None else {}),
    )


def test_a_successful_call_is_archived_and_reads_back() -> None:
    """The client stores the body gzipped and the archive returns it unchanged."""
    games = [{"id": 1, "homeTeam": "Ohio State"}]
    with _client(games) as client:
        client.get("/games", {"year": 2026, "week": 1})

    stored = RawResponse.objects.get()
    assert stored.call == ApiCallLog.objects.get()
    assert (stored.endpoint, stored.season) == ("/games", 2026)
    assert stored.params_hash == params_hash({"week": 1, "year": 2026})
    assert gzip.decompress(bytes(stored.body.body_gz)) == json.dumps(games).encode()
    assert stored.sha256 == stored.body.sha256
    assert raw_archive.read_body(stored) == games


def test_params_hash_ignores_key_order() -> None:
    """The same params in another order hash the same."""
    assert params_hash({"year": 1, "week": 2}) == params_hash({"week": 2, "year": 1})


def test_an_unchanged_resync_stores_no_second_body() -> None:
    """Identical bodies share one RawBody; a changed body adds one."""
    with _client([1], [1], [2]) as client:
        for _ in range(3):
            client.get("/games", {"year": 2026})

    assert RawResponse.objects.count() == 3
    assert RawBody.objects.count() == 2
    first, second, third = RawResponse.objects.order_by("id")
    assert first.body_id == second.body_id != third.body_id


def test_listing_responses_does_not_load_bodies() -> None:
    """The metadata table has no body column; bodies sit in their own table."""
    names = {field.name for field in RawResponse._meta.get_fields()}
    assert "body_gz" not in names
    assert {f.name for f in RawBody._meta.get_fields()} >= {"body_gz"}


def _failing_client(response: httpx.Response) -> CfbdClient:
    """Return a client whose every request gets ``response``."""
    return CfbdClient(
        api_key="test-key-0123456789",
        base_url="https://cfbd.test",
        transport=httpx.MockTransport(lambda _: response),
        sleep=lambda _: None,
        max_retries=0,
    )


def _failure(body: bytes = b"bad year") -> RawResponse:
    """Archive a failed call's body and return its row."""
    call = ApiCallLogFactory.create(status_code=400, outcome="http_error")
    row = raw_archive.record_failure(call, {"year": 2026}, body, "text/plain")
    assert row is not None
    return row


@pytest.mark.parametrize(
    ("response", "status"),
    [
        (httpx.Response(400, content=b'{"error":"bad gameId"}'), 400),
        (httpx.Response(404, content=b"{}"), 404),
        (httpx.Response(500, content=b"<html>oops</html>"), 500),
        (httpx.Response(429, content=b"slow down"), 429),
        (httpx.Response(200, content=b"not json"), 200),
    ],
)
def test_failed_calls_keep_their_body_as_not_ok(
    response: httpx.Response, status: int
) -> None:
    """A failure with a body is archived with its status and ``ok`` False."""
    client = _failing_client(response)
    with client, pytest.raises(Exception, match="CFBD"):
        client.get("/games", {"year": 2026})
    row = RawResponse.objects.get()
    assert (row.ok, row.status_code, row.truncated) == (False, status, False)
    assert gzip.decompress(bytes(row.body.body_gz)) == response.content


def test_a_failed_call_with_no_body_or_no_response_stores_nothing() -> None:
    """An empty body (HTTP 204) and a network error leave no archive row."""
    client = _failing_client(httpx.Response(204))
    with client, pytest.raises(Exception, match="CFBD"):
        client.get("/games")

    def refuse(request: httpx.Request) -> httpx.Response:
        """Simulate a dropped connection."""
        raise httpx.ConnectError("down", request=request)

    down = CfbdClient(
        api_key="test-key-0123456789",
        base_url="https://cfbd.test",
        transport=httpx.MockTransport(refuse),
        sleep=lambda _: None,
        max_retries=0,
    )
    with down, pytest.raises(Exception, match="CFBD"):
        down.get("/games")
    assert RawResponse.objects.count() == 0


def test_identical_failed_bodies_share_one_stored_body() -> None:
    """Repeating the same error adds rows but one body."""
    for _ in range(3):
        _failure()
    assert RawResponse.objects.count() == 3
    assert RawBody.objects.count() == 1


def test_an_oversized_failed_body_is_cut_and_flagged() -> None:
    """A body past the cap keeps its first bytes and sets ``truncated``."""
    big = b"x" * (raw_archive.ERROR_BODY_MAX_BYTES + 10)
    row = _failure(body=big)
    assert row.truncated
    assert row.body.raw_bytes == raw_archive.ERROR_BODY_MAX_BYTES


def test_the_api_key_is_never_stored() -> None:
    """The key travels in a header, so no archive row or body holds it."""
    client = _failing_client(httpx.Response(400, content=b"bad"))
    with client, pytest.raises(Exception, match="CFBD"):
        client.get("/games")
    assert b"test-key-0123456789" not in bytes(RawBody.objects.get().body_gz)
    assert "test-key-0123456789" not in str(list(RawResponse.objects.values()))


def test_failed_bodies_are_never_read_back_as_data() -> None:
    """``latest`` and ``ArchiveClient`` ignore a newer failure for the same request."""
    ok = RawResponseFactory.create()
    call = ApiCallLogFactory.create(status_code=500, outcome="http_error")
    raw_archive.record_failure(call, {"year": 2026, "week": 1}, b"[]")
    failure = RawResponse.objects.get(ok=False)
    failure.endpoint = "/games"
    failure.fetched_at = ok.fetched_at + timedelta(days=1)
    failure.save()
    assert raw_archive.latest("/games", {"year": 2026, "week": 1}) == ok
    with pytest.raises(ArchiveMissError):
        raw_archive.latest("/games", {"year": 2026})


def test_failures_are_excluded_from_season_size() -> None:
    """The size report counts successful bodies only."""
    _failure()
    assert raw_archive.season_size(2026) == (0, 0)


def test_failure_retention_by_age() -> None:
    """Failures older than RAW_ERROR_RETENTION_DAYS are pruned; successes stay."""
    keep = RawResponseFactory.create()
    old = _failure()
    old.fetched_at = timezone.now() - timedelta(days=31)
    old.save()
    fresh = _failure(body=b"other")
    raw_archive.prune(2026)
    assert set(RawResponse.objects.values_list("pk", flat=True)) == {keep.pk, fresh.pk}


def test_failure_retention_keeps_the_newest_few_per_request() -> None:
    """Only the newest five failures of one request survive."""
    rows = [_failure(body=f"e{i}".encode()) for i in range(7)]
    for i, row in enumerate(rows):
        row.fetched_at = timezone.now() - timedelta(hours=7 - i)
        row.save()
    raw_archive.prune(2026)
    kept = set(RawResponse.objects.values_list("pk", flat=True))
    assert kept == {r.pk for r in rows[2:]}
    assert RawBody.objects.count() == 5


def test_failure_retention_enforces_the_size_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Over RAW_ERROR_ARCHIVE_MAX_MB the oldest failures go first."""
    monkeypatch.setenv("RAW_ERROR_ARCHIVE_MAX_MB", "1")
    monkeypatch.setattr(raw_archive, "ERROR_BODY_MAX_BYTES", 700_000)
    noise = secrets.token_bytes(600_000)  # incompressible, so ~600 KB each
    rows = [_failure(body=noise[:i] + b"." * 5 + noise[i:]) for i in (1, 2)]
    for i, row in enumerate(rows):
        row.fetched_at = timezone.now() - timedelta(hours=2 - i)
        row.save()
    raw_archive.prune(2026)
    assert list(RawResponse.objects.values_list("pk", flat=True)) == [rows[1].pk]


def test_a_failed_archive_write_never_fails_the_call(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The call returns its body and keeps its ledger row when archiving breaks."""

    def broken(**_: object) -> None:
        """Simulate a database error while writing the body."""
        raise RuntimeError("disk full")

    monkeypatch.setattr(RawBody.objects, "get_or_create", broken)
    with transaction.atomic(), _client([1, 2]) as client:
        assert client.get("/games", {"year": 2026}) == [1, 2]
        # The surrounding transaction is still usable afterwards.
        assert ApiCallLog.objects.count() == 1
    assert RawResponse.objects.count() == 0
    assert "Could not archive" in caplog.text


def test_retention_keeps_every_response_of_the_current_season() -> None:
    """Nothing from the current season is deleted, even with repeated bodies."""
    shared = RawBodyFactory.create()
    for day in range(3):
        _archive("/games", 2026, T0 + timedelta(days=day), body=shared)
    assert raw_archive.prune(2026) == 0
    assert RawResponse.objects.count() == 3


def test_retention_keeps_only_the_newest_response_for_older_seasons() -> None:
    """Older seasons keep the newest response per endpoint and params only."""
    old = [_archive("/games", 2024, T0 + timedelta(days=d)) for d in range(3)]
    other = _archive("/teams", 2024, T0)
    seasonless = [
        _archive("/conferences", None, T0 + timedelta(days=d)) for d in range(2)
    ]
    current = _archive("/games", 2026, T0)

    assert raw_archive.prune(2026) == 3
    kept = set(RawResponse.objects.values_list("pk", flat=True))
    assert kept == {old[2].pk, other.pk, seasonless[1].pk, current.pk}
    # Bodies nothing points at any more are gone; shared ones stay.
    assert RawBody.objects.count() == 4


def test_retention_keeps_a_body_still_used_by_a_kept_response() -> None:
    """A body shared with a surviving response is not deleted."""
    shared = RawBodyFactory.create()
    _archive("/games", 2024, T0, body=shared)
    newest = _archive("/games", 2024, T0 + timedelta(days=1), body=shared)
    raw_archive.prune(2026)
    assert list(RawResponse.objects.all()) == [newest]
    assert RawBody.objects.filter(pk=shared.pk).exists()


def test_the_prune_task_applies_retention_for_the_current_season(
    frozen_now: datetime,
) -> None:
    """The task prunes relative to today's season (2026 on the frozen date)."""
    _archive("/games", 2024, T0)
    _archive("/games", 2024, T0 + timedelta(days=1))
    result = prune_raw_archive.func()
    assert result == 1


def test_archive_client_answers_from_the_newest_body_without_calls() -> None:
    """The archive client returns the latest body and writes no ledger row."""
    with _client([1], [2]) as live:
        live.get("/games", {"year": 2026, "week": None})
        live.get("/games", {"year": 2026})
    calls = ApiCallLog.objects.count()

    with ArchiveClient() as archive:
        assert archive.get("/games", {"year": 2026, "week": None}) == [2]
    assert ApiCallLog.objects.count() == calls


def test_archive_client_raises_for_a_request_never_archived() -> None:
    """A missing request is an ArchiveMissError, not an empty list."""
    with ArchiveClient() as archive, pytest.raises(ArchiveMissError):
        archive.get("/games", {"year": 1999})


def test_season_size_counts_each_distinct_body_once() -> None:
    """The size report sums compressed and raw bytes of distinct bodies."""
    shared = RawBodyFactory.create()
    _archive("/games", 2026, T0, body=shared)
    _archive("/games", 2026, T0 + timedelta(days=1), body=shared)
    compressed, raw = raw_archive.season_size(2026)
    assert compressed == len(bytes(shared.body_gz))
    assert raw == shared.raw_bytes
    assert raw_archive.season_size(1999) == (0, 0)


def test_the_size_command_reports_each_season() -> None:
    """The management command prints stored and raw megabytes per season."""
    _archive("/games", 2026, T0)
    _archive("/games", 2025, T0)
    out = StringIO()
    call_command("raw_archive_size", season=2026, stdout=out)
    text = out.getvalue()
    assert text.startswith("2026: 1 responses")
    assert "2025" not in text
