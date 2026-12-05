"""Tests for the raw response archive: writing, dedupe, retention and reading."""

import gzip
import json
from datetime import UTC, datetime, timedelta
from io import StringIO

import httpx
import pytest
from django.core.management import call_command
from django.db import transaction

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


def test_failed_calls_are_not_archived() -> None:
    """5xx, 4xx and invalid bodies leave the archive empty."""
    for response in (
        httpx.Response(404, content=b"{}"),
        httpx.Response(200, content=b"not json"),
    ):
        client = CfbdClient(
            api_key="test-key-0123456789",
            base_url="https://cfbd.test",
            transport=httpx.MockTransport(lambda _, r=response: r),
        )
        with client, pytest.raises(Exception, match="CFBD"):
            client.get("/games")
    assert RawResponse.objects.count() == 0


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
