"""Tests for the logging filters and the JSON formatter."""

import json
import logging
import secrets
import sys

import pytest
from django.test import RequestFactory

from config.env import Env
from core.log.context import (
    NO_REQUEST_ID,
    REQUEST_ID_META_KEY,
    reset_request_id,
    set_request_id,
)
from core.log.filters import (
    HealthCheckAccessFilter,
    RequestIdFilter,
    SecretRedactionFilter,
    record_extras,
)
from core.log.formatters import JsonFormatter
from core.log.redaction import REDACTED


def make_record(
    msg: str,
    *args: object,
    extra: dict[str, object] | None = None,
    exc_info: bool = False,
) -> logging.LogRecord:
    """Build a record as ``logger.info(msg, *args, extra=extra)`` would."""
    info = sys.exc_info() if exc_info else None
    return logging.getLogger("tests").makeRecord(
        "tests", logging.INFO, __file__, 1, msg, args, info, extra=extra
    )


def test_request_id_filter_uses_current_id() -> None:
    """Inside a request, records carry that request's id."""
    token = set_request_id("abc123")
    try:
        record = make_record("hello")
        assert RequestIdFilter().filter(record) is True
    finally:
        reset_request_id(token)
    assert getattr(record, "request_id", None) == "abc123"


def test_request_id_filter_outside_request() -> None:
    """Outside a request, records carry the placeholder id."""
    record = make_record("hello")
    RequestIdFilter().filter(record)
    assert getattr(record, "request_id", None) == NO_REQUEST_ID


def test_redaction_filter_masks_secret_env_values() -> None:
    """With no explicit values, the filter masks every secret env variable."""
    key = secrets.token_urlsafe(24)
    environ = Env({"CFBD_API_KEY": key, "SITE": "public-value-not-secret"})
    environ.get_str("CFBD_API_KEY", default="", description="CFBD key", secret=True)
    environ.get_str("SITE", default="", description="Not a secret")
    assert environ.secret_values() == [key]

    record = make_record("key is %s, site is %s", key, "public-value-not-secret")
    SecretRedactionFilter(environ.secret_values()).filter(record)
    assert record.getMessage() == f"key is {REDACTED}, site is public-value-not-secret"


def test_redaction_filter_reads_project_env_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The default constructor masks the project's secret env values."""
    secret_key = secrets.token_urlsafe(32)
    monkeypatch.setenv("SECRET_KEY", secret_key)
    redaction = SecretRedactionFilter()
    record = make_record("signing with %s", secret_key)
    redaction.filter(record)
    assert record.getMessage() == f"signing with {REDACTED}"


def test_redaction_filter_masks_args_traceback_stack_and_extras() -> None:
    """Message arguments, tracebacks, stacks and string extras are all masked."""
    token = secrets.token_urlsafe(32)
    try:
        raise ValueError(f"bad invite /invite/{token}/")
    except ValueError:
        record = make_record(
            "redeeming %s",
            f"/invite/{token}/",
            extra={"path": f"/invite/{token}/"},
            exc_info=True,
        )
    record.stack_info = f"Stack: token={token}"
    SecretRedactionFilter([]).filter(record)

    rendered = logging.Formatter().format(record)
    assert token not in rendered
    assert token not in getattr(record, "path", "")
    assert token not in str(record.args)
    assert f"/invite/{REDACTED}/" in rendered


def test_redaction_filter_survives_bad_format_string() -> None:
    """A message whose arguments do not match is still logged, and masked."""
    record = make_record("only one %s %s", "token=abc123")
    assert SecretRedactionFilter([]).filter(record) is True
    assert "abc123" not in record.getMessage()


def test_record_extras_returns_only_extra_values() -> None:
    """Standard record attributes are not reported as extras."""
    record = make_record("hello", extra={"sync_run": 7})
    assert record_extras(record) == {"sync_run": 7}


def test_json_formatter_writes_one_object_per_line() -> None:
    """The JSON formatter includes the core keys and scalar extras only."""
    record = make_record(
        "synced %d teams", 130, extra={"season": 2026, "request": object()}
    )
    RequestIdFilter().filter(record)
    line = JsonFormatter().format(record)

    assert "\n" not in line
    payload = json.loads(line)
    assert payload["level"] == "INFO"
    assert payload["logger"] == "tests"
    assert payload["message"] == "synced 130 teams"
    assert payload["request_id"] == NO_REQUEST_ID
    assert payload["season"] == 2026
    assert "request" not in payload
    assert payload["timestamp"].endswith("+00:00")


def test_json_formatter_includes_exception_and_stack() -> None:
    """Tracebacks and stacks appear under their own keys."""
    try:
        raise RuntimeError("boom")
    except RuntimeError:
        record = make_record("failed", exc_info=True)
    record.stack_info = "Stack: here"
    payload = json.loads(JsonFormatter().format(record))
    assert "RuntimeError: boom" in payload["exception"]
    assert payload["stack"] == "Stack: here"


def test_redaction_filter_masks_extras_named_as_secrets() -> None:
    """An extra whose name says it is secret is masked whatever its value."""
    extra: dict[str, object] = {
        "invite_token": "plain",  # nosec B105  # dummy test value
        "setup_token": 123,
    }
    record = make_record("redeemed", extra=extra)
    SecretRedactionFilter([]).filter(record)
    assert getattr(record, "invite_token", None) == REDACTED
    assert getattr(record, "setup_token", None) == REDACTED


def test_request_id_filter_falls_back_to_django_request() -> None:
    """Django's own request records get the id the middleware stored on the request."""
    request = RequestFactory().get("/")
    request.META[REQUEST_ID_META_KEY] = "from-request"
    record = make_record("Not Found: /", extra={"request": request})
    RequestIdFilter().filter(record)
    assert getattr(record, "request_id", None) == "from-request"


def _access_record(request_line: object, status_code: object) -> logging.LogRecord:
    """Build a record as runserver's access log (``django.server``) does."""
    record = logging.LogRecord(
        "django.server",
        logging.INFO,
        __file__,
        1,
        '"%s" %s %s',
        (request_line, str(status_code), "15"),
        None,
    )
    record.status_code = status_code
    return record


@pytest.mark.parametrize(
    "request_line",
    ["GET /healthz HTTP/1.1", "HEAD /readyz HTTP/1.1", "GET /readyz?x=1 HTTP/1.1"],
)
def test_access_filter_drops_successful_probes(request_line: str) -> None:
    """Successful health probes are not logged."""
    assert not HealthCheckAccessFilter().filter(_access_record(request_line, 200))


def test_access_filter_keeps_failed_probes() -> None:
    """A 503 from ``/readyz`` is still logged."""
    assert HealthCheckAccessFilter().filter(_access_record("GET /readyz HTTP/1.1", 503))


@pytest.mark.parametrize(
    ("request_line", "status_code"),
    [
        ("GET / HTTP/1.1", 200),
        ("GET /healthz/ HTTP/1.1", 200),
        ("garbage", 200),
        (b"GET /healthz HTTP/1.1", 200),
        ("GET /healthz HTTP/1.1", None),
    ],
)
def test_access_filter_keeps_everything_else(
    request_line: object, status_code: object
) -> None:
    """Other paths and records it cannot parse are kept."""
    assert HealthCheckAccessFilter().filter(_access_record(request_line, status_code))


def test_access_filter_keeps_records_without_arguments() -> None:
    """A record with no request line is kept."""
    record = logging.LogRecord(
        "django.server", logging.INFO, __file__, 1, "hi", None, None
    )
    record.status_code = 200
    assert HealthCheckAccessFilter().filter(record)
