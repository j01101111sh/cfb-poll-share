"""Tests for ``RequestSummaryMiddleware``."""

import logging
from collections.abc import Callable

import pytest
from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.test import Client, RequestFactory, override_settings

from config.env import env
from core.middleware import request_summary
from core.middleware.request_summary import RequestSummaryMiddleware

LOGGER = "core.middleware.request_summary"


class FakeClock:
    """A clock that advances only when told to."""

    def __init__(self) -> None:
        """Start at zero."""
        self.now = 0.0

    def __call__(self) -> float:
        """Return the current fake reading."""
        return self.now


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> FakeClock:
    """Replace the middleware's clock with one the test controls."""
    fake = FakeClock()
    monkeypatch.setattr(request_summary, "_now", fake)
    return fake


def _run(
    clock: FakeClock, path: str, *, takes: float, status: int = 200
) -> HttpResponse:
    """Send a GET for ``path`` through the middleware to a view taking ``takes`` s."""

    def view(request: HttpRequest) -> HttpResponse:
        """Advance the clock, then answer with ``status``."""
        clock.now += takes
        return HttpResponse(status=status)

    middleware: Callable[[HttpRequest], HttpResponse] = RequestSummaryMiddleware(view)
    return middleware(RequestFactory().get(path, {"q": "private"}))


def _lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    """Return the middleware's log messages."""
    return [r.getMessage() for r in caplog.records if r.name == LOGGER]


def test_fast_successful_request_logs_nothing(
    clock: FakeClock, caplog: pytest.LogCaptureFixture
) -> None:
    """A request under the threshold with a 2xx status leaves no line."""
    with caplog.at_level(logging.INFO):
        _run(clock, "/rankings/", takes=0.5)
    assert _lines(caplog) == []


@override_settings(SLOW_REQUEST_SECONDS=2)
def test_slow_request_logs_one_summary_line(
    clock: FakeClock, caplog: pytest.LogCaptureFixture
) -> None:
    """A request at the threshold logs method, path, status and duration."""
    with caplog.at_level(logging.INFO):
        _run(clock, "/rankings/", takes=2.0)
    assert _lines(caplog) == [
        "Request GET /rankings/ status=200 duration_ms=2000 slow=true"
    ]


def test_server_error_logs_even_when_fast(
    clock: FakeClock, caplog: pytest.LogCaptureFixture
) -> None:
    """A 5xx response is logged whatever its duration; the query is left out."""
    with caplog.at_level(logging.INFO):
        _run(clock, "/rankings/", takes=0.1, status=503)
    assert _lines(caplog) == ["Request GET /rankings/ status=503 duration_ms=100"]


def test_client_error_is_not_logged(
    clock: FakeClock, caplog: pytest.LogCaptureFixture
) -> None:
    """A fast 404 is Django's to log, not this middleware's."""
    with caplog.at_level(logging.INFO):
        _run(clock, "/nowhere/", takes=0.1, status=404)
    assert _lines(caplog) == []


@pytest.mark.parametrize("path", ["/setup/abc123/", "/accounts/invite/abc123/"])
def test_token_paths_are_never_logged(
    clock: FakeClock, caplog: pytest.LogCaptureFixture, path: str
) -> None:
    """Even a slow failure on an invite or setup path writes no line."""
    with caplog.at_level(logging.INFO):
        _run(clock, path, takes=9.0, status=500)
    assert _lines(caplog) == []
    assert "abc123" not in caplog.text


@pytest.mark.django_db
def test_health_probes_are_not_logged(
    clock: FakeClock, caplog: pytest.LogCaptureFixture, client: Client
) -> None:
    """The health middleware answers before this one, so probes leave no line."""
    with caplog.at_level(logging.INFO), override_settings(SLOW_REQUEST_SECONDS=0):
        client.get("/healthz")
    assert _lines(caplog) == []


def test_slow_request_seconds_defaults_to_two() -> None:
    """The setting is registered with a default of 2 seconds."""
    variable = next(v for v in env.variables if v.name == "SLOW_REQUEST_SECONDS")
    assert variable.default == 2


def test_middleware_runs_after_the_health_check_middleware() -> None:
    """Probes are answered first; the request id middleware still comes first."""
    order = settings.MIDDLEWARE
    assert order.index("core.middleware.request_summary.RequestSummaryMiddleware") > (
        order.index("core.middleware.health_checks.HealthCheckMiddleware")
    )
