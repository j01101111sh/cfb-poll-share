"""Tests for the Gunicorn settings module the web role starts with."""

import importlib
import json
import os
import subprocess  # nosec B404  # runs only this repo's own interpreter
import sys

from django.conf import settings
from pytest_django.fixtures import Settings

import config.gunicorn
from config.env import env


def test_workers_follow_web_concurrency(settings: Settings) -> None:
    """The worker count comes from the ``WEB_CONCURRENCY`` setting."""
    settings.WEB_CONCURRENCY = 5
    module = importlib.reload(config.gunicorn)
    assert module.workers == 5


def test_web_concurrency_defaults_to_two() -> None:
    """Without ``WEB_CONCURRENCY`` set, the base settings register a default of 2."""
    variable = next(var for var in env.variables if var.name == "WEB_CONCURRENCY")
    assert variable.default == 2
    assert variable.type_name == "int"


def test_binds_inside_container_without_control_socket() -> None:
    """Gunicorn listens on port 8000 and writes no control socket to ``/app``."""
    module = importlib.reload(config.gunicorn)
    assert module.bind == "0.0.0.0:8000"  # nosec B104  # asserting the value, not binding
    assert module.control_socket_disable is True
    assert module.accesslog is None
    assert module.worker_tmp_dir == "/dev/shm"  # nosec B108  # asserting the value


def test_sigterm_lets_requests_finish_for_thirty_seconds() -> None:
    """A graceful stop waits up to 30 seconds for in-flight requests."""
    module = importlib.reload(config.gunicorn)
    assert module.graceful_timeout == 30


def test_gunicorn_uses_the_django_logging_config() -> None:
    """Gunicorn's logging comes from ``LOGGING``, not its own plain-text default."""
    module = importlib.reload(config.gunicorn)
    assert module.logconfig_dict is settings.LOGGING
    assert module.logconfig_dict["loggers"]["gunicorn.error"]["handlers"] == ["console"]


def _run_gunicorn_error_log(settings_module: str) -> str:
    """Apply Gunicorn's logging setup in a fresh interpreter and log one error line."""
    child_env = {
        **os.environ,
        "SECRET_KEY": "test-only-not-secret",  # nosec B105  # dummy test value
        "APP_BASE_URL": "https://stats.example.com",
        "DATABASE_URL": "postgres://u:p@db:5432/app",
        "REDIS_URL": "redis://cache:6379/0",
        "DJANGO_SETTINGS_MODULE": settings_module,
    }
    code = (
        "import django; django.setup(); "
        "import config.gunicorn as g; "
        "from gunicorn.config import Config; "
        "from gunicorn.glogging import Logger; "
        "cfg = Config(); cfg.set('logconfig_dict', g.logconfig_dict); "
        "log = Logger(cfg); "
        "log.error('worker timeout, token=%s', 'hunter2hunter2'); "
        "import logging; logging.getLogger('gunicorn.access').info('ACCESSLINE')"
    )
    result = subprocess.run(  # nosec B603  # fixed interpreter and arguments
        [sys.executable, "-c", code],
        cwd=settings.BASE_DIR,
        env=child_env,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stderr + result.stdout


def test_gunicorn_error_log_is_json_and_redacted_in_prod() -> None:
    """A ``gunicorn.error`` record is one JSON line with secrets masked."""
    lines = _run_gunicorn_error_log("config.settings.prod").strip().splitlines()
    payload = json.loads(lines[-1])
    assert payload["logger"] == "gunicorn.error"
    assert "worker timeout" in payload["message"]
    assert "hunter2hunter2" not in lines[-1]


def test_gunicorn_access_log_stays_off() -> None:
    """An INFO line on the access logger is dropped, though a logconfig_dict is set."""
    output = _run_gunicorn_error_log("config.settings.test")
    assert "ACCESSLINE" not in output
