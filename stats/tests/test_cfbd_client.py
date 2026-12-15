"""Tests for the CFBD client, its call ledger and the quota guard.

Every request goes through ``httpx.MockTransport``, so nothing touches the
network, and responses come from the recorded fixtures.
"""

import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
import time_machine
from django.test import override_settings

from core.log.redaction import redact
from core.services.runtime_settings import invalidate_cache
from core.services.secret_settings import set_secret
from core.tests.support.cfbd_fixtures import JSONValue
from stats.models import ApiCallLog, CfbdQuotaState
from stats.services import cfbd_quota
from stats.services.cfbd_client import CfbdClient, build_client
from stats.services.cfbd_errors import (
    CfbdNoContentError,
    CfbdNotConfiguredError,
    CfbdQuotaExhaustedError,
    CfbdRequestError,
)
from stats.tests.factories import ApiCallLogFactory, SyncRunFactory

API_KEY = "test-key-0123456789"
Handler = Callable[[httpx.Request], httpx.Response]

pytestmark = pytest.mark.django_db


class Recorder:
    """A transport handler that replays queued responses and notes each request."""

    def __init__(self, *responses: httpx.Response | Exception) -> None:
        """Queue ``responses``; an exception in the queue is raised instead."""
        self.queue = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        """Return the next queued response for ``request``."""
        self.requests.append(request)
        item = self.queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _client(
    recorder: Recorder,
    sleeps: list[float] | None = None,
    **options: Any,  # noqa: ANN401  # forwarded as-is to CfbdClient
) -> CfbdClient:
    """Build a client on a mock transport that records its sleeps instead of waiting."""
    waits = sleeps if sleeps is not None else []
    return CfbdClient(
        api_key=API_KEY,
        base_url="https://cfbd.test",
        transport=httpx.MockTransport(recorder),
        sleep=waits.append,
        **options,
    )


def _json(body: JSONValue, status: int = 200) -> httpx.Response:
    """Return a response carrying ``body`` as JSON."""
    return httpx.Response(status, content=json.dumps(body).encode())


def test_get_returns_the_recorded_body_and_logs_the_call(
    cfbd_fixture: Callable[[str], JSONValue], frozen_now: datetime
) -> None:
    """A successful call returns the body and writes one ledger row."""
    games = cfbd_fixture("games_example")
    recorder = Recorder(_json(games))
    run = SyncRunFactory.create()
    with _client(recorder, sync_run_id=run.pk) as client:
        body = client.get("/games", {"year": 2025, "week": 1, "team": None})

    assert body == games
    row = ApiCallLog.objects.get()
    assert row.endpoint == "/games"
    assert row.params == {"year": 2025, "week": 1}
    assert row.status_code == 200
    assert row.outcome == ApiCallLog.Outcome.OK
    assert row.attempt == 1
    assert row.response_bytes == len(json.dumps(games))
    assert row.duration_ms >= 0
    assert row.sync_run == run
    assert row.requested_at == frozen_now


def test_request_carries_bearer_auth_and_query(
    cfbd_fixture: Callable[[str], JSONValue],
) -> None:
    """The key goes in the Authorization header, never in the URL."""
    recorder = Recorder(_json([]))
    with _client(recorder) as client:
        client.get("/games", {"year": 2025})

    request = recorder.requests[0]
    assert request.headers["Authorization"] == f"Bearer {API_KEY}"
    assert str(request.url) == "https://cfbd.test/games?year=2025"
    assert API_KEY not in str(request.url)


def test_5xx_is_retried_with_doubling_backoff_and_each_attempt_is_logged() -> None:
    """Two 500s then success: three rows, waits of 2s and 4s."""
    recorder = Recorder(httpx.Response(500), httpx.Response(503), _json([1]))
    sleeps: list[float] = []
    with _client(recorder, sleeps, backoff_seconds=2) as client:
        assert client.get("/teams") == [1]

    assert sleeps == [2, 4]
    rows = list(ApiCallLog.objects.order_by("attempt"))
    assert [r.attempt for r in rows] == [1, 2, 3]
    assert [r.status_code for r in rows] == [500, 503, 200]
    assert [r.outcome for r in rows] == [
        ApiCallLog.Outcome.HTTP_ERROR,
        ApiCallLog.Outcome.HTTP_ERROR,
        ApiCallLog.Outcome.OK,
    ]


def test_retries_stop_after_the_limit() -> None:
    """With max_retries=2 a persistent 500 is tried three times, then raises."""
    recorder = Recorder(*[httpx.Response(500) for _ in range(3)])
    with (
        _client(recorder, max_retries=2) as client,
        pytest.raises(CfbdRequestError) as exc,
    ):
        client.get("/teams")

    assert exc.value.status_code == 500
    assert len(recorder.requests) == 3
    assert ApiCallLog.objects.count() == 3


def test_network_errors_are_retried_and_logged_without_a_status() -> None:
    """A timeout is logged with no status code, then the retry succeeds."""
    recorder = Recorder(httpx.ReadTimeout("slow"), _json({"ok": True}))
    with _client(recorder) as client:
        assert client.get("/info") == {"ok": True}

    first, second = ApiCallLog.objects.order_by("attempt")
    assert first.outcome == ApiCallLog.Outcome.NETWORK_ERROR
    assert first.status_code is None
    assert first.error == "ReadTimeout"
    assert second.outcome == ApiCallLog.Outcome.OK


def test_429_stops_the_run_without_retrying(frozen_now: datetime) -> None:
    """A 429 raises at once, logs one row and marks the quota exhausted."""
    recorder = Recorder(httpx.Response(429))
    sleeps: list[float] = []
    with (
        _client(recorder, sleeps) as client,
        pytest.raises(CfbdQuotaExhaustedError) as exc,
    ):
        client.get("/games")

    assert len(recorder.requests) == 1
    assert sleeps == []
    assert ApiCallLog.objects.get().outcome == ApiCallLog.Outcome.RATE_LIMITED
    # No Retry-After header, so the quota is assumed to reset next month.
    assert exc.value.exhausted_until == datetime(2026, 10, 1, tzinfo=UTC)
    assert CfbdQuotaState.load().exhausted_until == exc.value.exhausted_until


def test_429_honours_retry_after(frozen_now: datetime) -> None:
    """A numeric Retry-After header sets the reset time."""
    recorder = Recorder(httpx.Response(429, headers={"Retry-After": "3600"}))
    with _client(recorder) as client, pytest.raises(CfbdQuotaExhaustedError) as exc:
        client.get("/games")

    assert exc.value.exhausted_until == datetime(2026, 9, 5, 17, 0, tzinfo=UTC)


def test_no_request_is_sent_while_the_quota_is_exhausted(
    clock: time_machine.Traveller,
) -> None:
    """After a 429 the next call fails without a request, until the reset passes."""
    recorder = Recorder(httpx.Response(429, headers={"Retry-After": "60"}), _json([]))
    with _client(recorder) as client:
        with pytest.raises(CfbdQuotaExhaustedError):
            client.get("/games")
        with pytest.raises(CfbdQuotaExhaustedError):
            client.get("/games")
        assert len(recorder.requests) == 1
        assert ApiCallLog.objects.count() == 1

        clock.shift(61)
        assert client.get("/games") == []
        assert len(recorder.requests) == 2


def test_other_4xx_fail_without_retry() -> None:
    """A 401 is final: one request, one row, no sleeping."""
    recorder = Recorder(httpx.Response(401))
    sleeps: list[float] = []
    with _client(recorder, sleeps) as client, pytest.raises(CfbdRequestError) as exc:
        client.get("/games")

    assert exc.value.status_code == 401
    assert sleeps == []
    assert ApiCallLog.objects.get().status_code == 401
    assert CfbdQuotaState.load().exhausted_until is None


def test_a_body_that_is_not_json_is_logged_and_raises() -> None:
    """A 200 with an HTML body is an invalid_body failure, not retried."""
    recorder = Recorder(httpx.Response(200, content=b"<html>nope</html>"))
    with _client(recorder) as client, pytest.raises(CfbdRequestError):
        client.get("/games")

    row = ApiCallLog.objects.get()
    assert row.outcome == ApiCallLog.Outcome.INVALID_BODY
    assert row.response_bytes == len(b"<html>nope</html>")
    assert len(recorder.requests) == 1


def test_a_204_is_no_data_not_an_invalid_body() -> None:
    """An empty 204 raises CfbdNoContentError, logs OK with status 204, no retry."""
    recorder = Recorder(httpx.Response(204))
    sleeps: list[float] = []
    with _client(recorder, sleeps) as client, pytest.raises(CfbdNoContentError):
        client.get("/game/box/advanced", {"id": 1})

    row = ApiCallLog.objects.get()
    assert row.outcome == ApiCallLog.Outcome.OK
    assert row.status_code == 204
    assert len(recorder.requests) == 1
    assert sleeps == []


def test_the_key_never_reaches_the_ledger_or_the_logs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Neither the stored rows nor log output contain the key."""
    caplog.set_level("DEBUG")
    recorder = Recorder(httpx.Response(500), httpx.Response(429))
    with _client(recorder) as client, pytest.raises(CfbdQuotaExhaustedError):
        client.get("/games", {"year": 2025})

    stored = json.dumps(list(ApiCallLog.objects.values()), default=str)
    assert API_KEY not in stored
    assert API_KEY not in caplog.text
    # Registered for redaction, so it is masked if it ever does reach a log line.
    assert API_KEY not in redact(f"key was {API_KEY}")


def test_an_empty_key_is_refused() -> None:
    """A client cannot be built without a key, so nothing is sent."""
    with pytest.raises(CfbdNotConfiguredError):
        CfbdClient(api_key="", base_url="https://cfbd.test")


def test_build_client_needs_a_saved_key() -> None:
    """Without CFBD_API_KEY set, build_client refuses."""
    with pytest.raises(CfbdNotConfiguredError):
        build_client()


@override_settings(CFBD_BASE_URL="https://mirror.test", CFBD_MAX_RETRIES=0)
def test_build_client_reads_the_key_and_settings() -> None:
    """The key comes from the runtime setting; the rest from Django settings."""
    set_secret("CFBD_API_KEY", API_KEY)
    # Saves invalidate on commit, which a test transaction never reaches.
    invalidate_cache()
    recorder = Recorder(httpx.Response(500))
    with (
        build_client(transport=httpx.MockTransport(recorder)) as client,
        pytest.raises(CfbdRequestError),
    ):
        client.get("/games")

    request = recorder.requests[0]
    assert request.url.host == "mirror.test"
    assert request.headers["Authorization"] == f"Bearer {API_KEY}"
    # CFBD_MAX_RETRIES=0 means a single attempt.
    assert len(recorder.requests) == 1


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        (datetime(2026, 9, 5, 16, 0, tzinfo=UTC), datetime(2026, 10, 1, tzinfo=UTC)),
        (datetime(2026, 12, 31, 23, 59, tzinfo=UTC), datetime(2027, 1, 1, tzinfo=UTC)),
    ],
)
def test_next_reset_is_the_start_of_next_month(
    now: datetime, expected: datetime
) -> None:
    """The fallback reset is the first of next month, rolling over the year."""
    assert cfbd_quota.next_reset(now) == expected


def test_calls_this_month_counts_attempts_since_the_month_started(
    frozen_now: datetime,
) -> None:
    """Rows from earlier months do not count against this month."""
    ApiCallLogFactory.create(requested_at=datetime(2026, 8, 31, 23, 0, tzinfo=UTC))
    ApiCallLogFactory.create(requested_at=datetime(2026, 9, 1, 0, 0, tzinfo=UTC))
    ApiCallLogFactory.create(requested_at=frozen_now)

    assert cfbd_quota.calls_this_month(frozen_now) == 2


def test_clear_exhausted_lets_calls_resume(frozen_now: datetime) -> None:
    """Clearing a recorded 429 makes the quota available again."""
    cfbd_quota.mark_exhausted(datetime(2026, 10, 1, tzinfo=UTC), frozen_now)
    assert cfbd_quota.exhausted_until(frozen_now) is not None

    cfbd_quota.clear_exhausted()

    assert cfbd_quota.exhausted_until(frozen_now) is None
    assert str(CfbdQuotaState.load()) == "CFBD quota available"


def test_model_strings(frozen_now: datetime) -> None:
    """The ledger and quota rows describe themselves."""
    assert str(ApiCallLogFactory.create()) == "/games (ok)"
    cfbd_quota.mark_exhausted(datetime(2026, 10, 1, tzinfo=UTC), frozen_now)
    assert "exhausted until 2026-10-01" in str(CfbdQuotaState.load())


def test_http_error_log_keeps_the_start_of_the_body() -> None:
    """A 400's explanation is stored on the log row, on one line and capped."""
    body = "Bad  request:\n" + "x" * 500
    recorder = Recorder(httpx.Response(400, text=body))
    with _client(recorder) as client, pytest.raises(CfbdRequestError):
        client.get("/game/box/advanced", {"gameId": 1})

    row = ApiCallLog.objects.get()
    assert row.error.startswith("HTTP 400: Bad request: xxx")
    assert len(row.error) == 200


def test_http_error_with_an_empty_body_logs_no_error_text() -> None:
    """Nothing to quote means the error column stays empty."""
    recorder = Recorder(httpx.Response(404))
    with _client(recorder) as client, pytest.raises(CfbdRequestError):
        client.get("/teams")

    assert ApiCallLog.objects.get().error == ""
