"""Tests for the Gunicorn settings module the web role starts with."""

import importlib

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
