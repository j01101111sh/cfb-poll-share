"""Tests for the ``LOGGING`` configuration and the ``LOG_LEVEL`` variable."""

import io
import json
import logging
import logging.config
import os
import secrets
import subprocess  # nosec B404  # runs only this repo's own interpreter
import sys
from collections.abc import Iterator

import pytest
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.test import Client

from config.env import env
from config.log_config import (
    LOG_LEVELS,
    build_logging_config,
    parse_log_format,
    parse_log_level,
    parse_logger_levels,
)
from core.log.filters import GunicornHealthCheckAccessFilter, SecretRedactionFilter
from core.log.redaction import register_secret
from core.middleware.request_id import REQUEST_ID_HEADER


@pytest.fixture
def captured_logs(request: pytest.FixtureRequest) -> Iterator[io.StringIO]:
    """Apply ``build_logging_config`` and capture the console handler's output.

    The test's parameter, if any, chooses JSON output. Settings' ``LOGGING`` is
    restored afterwards.
    """
    json_output = bool(getattr(request, "param", False))
    logging.config.dictConfig(
        build_logging_config(level="INFO", json_output=json_output)
    )
    buffer = io.StringIO()
    handler = logging.getLogger().handlers[0]
    assert isinstance(handler, logging.StreamHandler)
    handler.setStream(buffer)
    yield buffer
    logging.config.dictConfig(settings.LOGGING)


@pytest.mark.parametrize("raw", ["debug", " INFO ", "Warning", "ERROR", "critical"])
def test_parse_log_level_accepts_standard_names(raw: str) -> None:
    """Level names are accepted in any case and normalised to upper case."""
    assert parse_log_level(raw) in LOG_LEVELS


def test_parse_log_level_rejects_unknown_names() -> None:
    """An unknown level fails at startup with a clear message."""
    with pytest.raises(ImproperlyConfigured, match="LOG_LEVEL"):
        parse_log_level("verbose")


def test_log_level_is_registered() -> None:
    """``LOG_LEVEL`` is registered with the env helper and defaults to INFO."""
    names = {var.name: var for var in env.variables}
    assert names["LOG_LEVEL"].default == "INFO"
    assert names["LOG_LEVEL"].secret is False


def test_settings_log_level_applies_to_root_and_django() -> None:
    """``LOG_LEVEL`` sets the root and ``django`` logger levels."""
    config = settings.LOGGING
    assert config["root"]["level"] == settings.LOG_LEVEL
    assert config["loggers"]["django"]["level"] == settings.LOG_LEVEL


def test_text_and_json_formatters_are_chosen_by_flag() -> None:
    """Text is the default; ``json_output`` switches the console to JSON."""
    text = build_logging_config(level="INFO", json_output=False)
    as_json = build_logging_config(level="INFO", json_output=True)
    assert text["handlers"]["console"]["formatter"] == "text"
    assert as_json["handlers"]["console"]["formatter"] == "json"


def test_console_handler_adds_request_id_then_redacts() -> None:
    """The console handler runs the request id filter, then redaction."""
    config = build_logging_config(level="INFO", json_output=False)
    assert config["handlers"]["console"]["filters"] == ["request_id", "redact_secrets"]


def test_text_lines_carry_request_id(captured_logs: io.StringIO) -> None:
    """A plain-text line outside a request shows the placeholder id."""
    logging.getLogger("stats.sync").info("synced %d teams", 130)
    assert (
        captured_logs.getvalue()
        .rstrip()
        .endswith("INFO [-] stats.sync: synced 130 teams")
    )


@pytest.mark.django_db
@pytest.mark.parametrize("captured_logs", [False, True], indirect=True)
def test_request_log_line_has_the_request_id(
    captured_logs: io.StringIO, client: Client
) -> None:
    """Django's own log line for a request carries that request's id."""
    response = client.get("/nowhere/")
    assert response[REQUEST_ID_HEADER] in captured_logs.getvalue()


@pytest.mark.django_db
@pytest.mark.parametrize("captured_logs", [False, True], indirect=True)
def test_no_secret_reaches_the_logs(captured_logs: io.StringIO, client: Client) -> None:
    """The CFBD key, invite tokens and setup tokens never reach the log output.

    Each secret is logged the ways real code is likely to: in the message, as
    an argument, in an exception, as an ``extra``, and in a request path that
    Django logs itself.
    """
    cfbd_key = secrets.token_urlsafe(32)
    invite_token = secrets.token_urlsafe(32)
    setup_token = secrets.token_urlsafe(32)
    # The CFBD client registers the key it loads, as E5-02 will.
    register_secret(cfbd_key)
    logger = logging.getLogger("core.tests")

    logger.info("calling CFBD with key %s", cfbd_key)
    logger.info("headers: %s", {"Authorization": f"Bearer {cfbd_key}"})
    logger.info(
        "created invite %s", f"https://stats.example.com/invite/{invite_token}/"
    )
    logger.warning("redeem failed", extra={"invite_token": invite_token})
    logger.info("setup token: %s", setup_token)
    try:
        raise ValueError(f"bad setup link /setup/{setup_token}/")
    except ValueError:
        logger.exception("setup failed")
    client.get(f"/invite/{invite_token}/")
    client.get(f"/setup/{setup_token}/?token={setup_token}")

    output = captured_logs.getvalue()
    assert "[REDACTED]" in output
    for secret in (cfbd_key, invite_token, setup_token):
        assert secret not in output


def test_prod_settings_log_json() -> None:
    """The prod settings write JSON lines; base (dev and test) writes text."""
    child_env = {
        **os.environ,
        "SECRET_KEY": "test-only-not-secret",  # nosec B105  # dummy test value
        "APP_BASE_URL": "https://stats.example.com",
        "DATABASE_URL": "postgres://u:p@db:5432/app",
        "REDIS_URL": "redis://cache:6379/0",
        "DJANGO_SETTINGS_MODULE": "config.settings.prod",
    }
    result = subprocess.run(  # nosec B603  # fixed interpreter and arguments
        [
            sys.executable,
            "-c",
            "import django, logging; django.setup(); "
            "logging.getLogger('stats').warning('ready')",
        ],
        cwd=settings.BASE_DIR,
        env=child_env,
        capture_output=True,
        text=True,
        check=True,
    )
    payload = json.loads(result.stderr.strip().splitlines()[-1])
    assert payload["message"] == "ready"
    assert payload["logger"] == "stats"
    assert settings.LOGGING["handlers"]["console"]["formatter"] == "text"


def test_runserver_access_log_skips_successful_health_probes() -> None:
    """The ``django.server`` logger drops successful ``/healthz`` and ``/readyz`` lines."""
    config = build_logging_config(level="INFO", json_output=False)
    assert config["loggers"]["django.server"]["filters"] == ["skip_health_checks"]
    assert (
        config["filters"]["skip_health_checks"]["()"]
        == "core.log.filters.HealthCheckAccessFilter"
    )


def _first_log_line(settings_module: str, **overrides: str) -> str:
    """Return the first line a fresh interpreter logs under ``settings_module``."""
    child_env = {
        **os.environ,
        "SECRET_KEY": "test-only-not-secret",  # nosec B105  # dummy test value
        "APP_BASE_URL": "https://stats.example.com",
        "DATABASE_URL": "postgres://u:p@db:5432/app",
        "REDIS_URL": "redis://cache:6379/0",
        "DJANGO_SETTINGS_MODULE": settings_module,
        **overrides,
    }
    result = subprocess.run(  # nosec B603  # fixed interpreter and arguments
        [
            sys.executable,
            "-c",
            "import django, logging; django.setup(); "
            "logging.getLogger('stats').warning('ready')",
        ],
        cwd=settings.BASE_DIR,
        env=child_env,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stderr.strip().splitlines()[-1]


@pytest.mark.parametrize(
    ("raw", "default", "expected"),
    [
        ("", "text", "text"),
        ("  ", "json", "json"),
        ("JSON", "text", "json"),
        (" Text ", "json", "text"),
    ],
)
def test_parse_log_format_uses_the_default_when_empty(
    raw: str, default: str, expected: str
) -> None:
    """An empty value keeps the profile default; others are case-insensitive."""
    assert parse_log_format(raw, default=default) == expected


def test_parse_log_format_rejects_unknown_formats() -> None:
    """An unknown format fails at startup with a clear message."""
    with pytest.raises(ImproperlyConfigured, match="LOG_FORMAT"):
        parse_log_format("yaml", default="text")


def test_log_format_is_registered_with_an_empty_default() -> None:
    """``LOG_FORMAT`` is registered; empty means the profile default."""
    names = {var.name: var for var in env.variables}
    assert names["LOG_FORMAT"].default == ""


def test_log_format_json_forces_json_outside_prod() -> None:
    """``LOG_FORMAT=json`` switches the dev and test profiles to JSON lines."""
    line = _first_log_line("config.settings.test", LOG_FORMAT="json")
    assert json.loads(line)["message"] == "ready"


def test_log_format_text_forces_text_in_prod() -> None:
    """``LOG_FORMAT=text`` switches prod to plain text lines."""
    line = _first_log_line("config.settings.prod", LOG_FORMAT="text")
    assert line.endswith("WARNING [-] stats: ready")


def test_invalid_log_format_stops_startup() -> None:
    """A bad ``LOG_FORMAT`` stops the settings from loading."""
    with pytest.raises(subprocess.CalledProcessError):
        _first_log_line("config.settings.test", LOG_FORMAT="yaml")


def test_parse_logger_levels_reads_a_comma_list() -> None:
    """Entries are trimmed, levels are upper-cased and blanks are skipped."""
    assert parse_logger_levels(" stats.sync=debug, django.db.backends = WARNING ,") == {
        "stats.sync": "DEBUG",
        "django.db.backends": "WARNING",
    }
    assert parse_logger_levels("") == {}


@pytest.mark.parametrize(
    "raw", ["stats.sync", "stats.sync=", "=DEBUG", "stats..sync=DEBUG", "a=LOUD"]
)
def test_parse_logger_levels_rejects_bad_entries(raw: str) -> None:
    """A malformed name, a missing level or an unknown level is an error."""
    with pytest.raises(ImproperlyConfigured, match="LOG_LEVELS"):
        parse_logger_levels(raw)


def test_logger_levels_are_applied_on_top_of_the_base_level() -> None:
    """Overrides add loggers and change the level of configured ones."""
    config = build_logging_config(
        level="INFO",
        json_output=False,
        logger_levels={"stats.sync": "DEBUG", "django": "WARNING"},
    )
    assert config["loggers"]["stats.sync"] == {"level": "DEBUG"}
    # django keeps its handler and its no-propagate rule; only the level moves.
    assert config["loggers"]["django"]["level"] == "WARNING"
    assert config["loggers"]["django"]["handlers"] == ["console"]
    assert config["root"]["level"] == "INFO"


def test_log_levels_setting_changes_a_logger_in_a_fresh_process() -> None:
    """``LOG_LEVELS`` lowers one logger below ``LOG_LEVEL`` at startup."""
    child_env = {
        **os.environ,
        "LOG_LEVEL": "WARNING",
        "LOG_LEVELS": "stats.sync=DEBUG",
        "DJANGO_SETTINGS_MODULE": "config.settings.test",
    }
    result = subprocess.run(  # nosec B603  # fixed interpreter and arguments
        [
            sys.executable,
            "-c",
            "import django, logging; django.setup(); "
            "logging.getLogger('stats.sync.games').debug('detail'); "
            "logging.getLogger('stats.other').debug('hidden')",
        ],
        cwd=settings.BASE_DIR,
        env=child_env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "detail" in result.stderr
    assert "hidden" not in result.stderr


def test_invalid_log_levels_stop_startup() -> None:
    """A bad ``LOG_LEVELS`` entry stops the settings from loading."""
    with pytest.raises(subprocess.CalledProcessError):
        _first_log_line("config.settings.test", LOG_LEVELS="stats.sync=LOUD")


def _run_with_sql_logging(settings_module: str) -> subprocess.CompletedProcess[str]:
    """Run one query in a fresh interpreter with ``LOG_SQL=true``."""
    child_env = {
        **os.environ,
        "SECRET_KEY": "test-only-not-secret",  # nosec B105  # dummy test value
        "APP_BASE_URL": "https://stats.example.com",
        "REDIS_URL": "redis://cache:6379/0",
        "LOG_SQL": "true",
        "DJANGO_SETTINGS_MODULE": settings_module,
    }
    return subprocess.run(  # nosec B603  # fixed interpreter and arguments
        [
            sys.executable,
            "-c",
            "import django; django.setup(); "
            "from django.db import connection; "
            "connection.cursor().execute('SELECT 1 AS logged_query')",
        ],
        cwd=settings.BASE_DIR,
        env=child_env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_log_sql_logs_queries_in_the_dev_settings() -> None:
    """``LOG_SQL=true`` writes each query to the log under the dev settings."""
    result = _run_with_sql_logging("config.settings.dev")
    assert "logged_query" in result.stderr
    assert "ignored" not in result.stderr


def test_log_sql_is_ignored_with_a_warning_outside_dev() -> None:
    """The test settings do not log queries and say why."""
    result = _run_with_sql_logging("config.settings.test")
    assert "logged_query" not in result.stderr
    assert "LOG_SQL is ignored" in result.stderr


def test_log_sql_defaults_to_off() -> None:
    """Queries are not logged unless asked for."""
    assert settings.LOG_SQL is False
    assert settings.LOG_SQL_REQUESTED is False


def _gunicorn_access_record(path: str, status: int) -> logging.LogRecord:
    """Return a record shaped like one Gunicorn access line."""
    atoms = {"h": "10.0.0.1", "r": f"GET {path} HTTP/1.1", "U": path, "s": str(status)}
    return logging.LogRecord(
        "gunicorn.access", logging.INFO, __file__, 1, "%(r)s %(s)s", atoms, None
    )


def test_gunicorn_access_logger_is_silent_unless_enabled() -> None:
    """The access logger is above INFO by default and at INFO when enabled."""
    off = build_logging_config(level="INFO", json_output=False)
    on = build_logging_config(level="INFO", json_output=False, gunicorn_access=True)
    assert off["loggers"]["gunicorn.access"]["level"] == "CRITICAL"
    assert on["loggers"]["gunicorn.access"]["level"] == "INFO"


@pytest.mark.parametrize(
    ("path", "status", "kept"),
    [
        ("/healthz", 200, False),
        ("/readyz", 204, False),
        ("/readyz", 503, True),
        ("/rankings/", 200, True),
    ],
)
def test_gunicorn_access_filter_drops_only_successful_probes(
    path: str, status: int, kept: bool
) -> None:
    """Health probes that succeeded are dropped; failures and real pages stay."""
    log_filter = GunicornHealthCheckAccessFilter()
    assert log_filter.filter(_gunicorn_access_record(path, status)) is kept


def test_gunicorn_access_lines_mask_invite_and_setup_links() -> None:
    """The redaction filter masks tokens in the request line's arguments."""
    invite = secrets.token_urlsafe(24)
    record = _gunicorn_access_record(f"/accounts/invite/{invite}/", 200)
    SecretRedactionFilter().filter(record)
    assert invite not in record.getMessage()
    assert "[REDACTED]" in record.getMessage()


def test_gunicorn_access_log_setting_defaults_to_off() -> None:
    """``GUNICORN_ACCESS_LOG`` is registered and off by default."""
    variable = next(v for v in env.variables if v.name == "GUNICORN_ACCESS_LOG")
    assert variable.default is False
    assert settings.GUNICORN_ACCESS_LOG is False
