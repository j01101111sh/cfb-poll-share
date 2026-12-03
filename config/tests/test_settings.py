"""Tests for the split settings modules and the variables they register."""

import importlib
import os
import subprocess  # nosec B404  # runs only this repo's own interpreter
import sys
from pathlib import Path

import pytest
from django.conf import settings
from django.db import connection

from config.env import env

BASE_DIR = Path(settings.BASE_DIR)
# Variables the prod settings must refuse to start without.
PROD_REQUIRED: tuple[str, ...] = (
    "SECRET_KEY",
    "ALLOWED_HOSTS",
    "DATABASE_URL",
    "REDIS_URL",
)
VALID_PROD_ENV: dict[str, str] = {
    "SECRET_KEY": "test-only-not-secret",  # nosec B105  # dummy test value
    "ALLOWED_HOSTS": "stats.example.com",
    "DATABASE_URL": "postgres://u:p@db:5432/app",
    "REDIS_URL": "redis://cache:6379/0",
}


def _env_example_names() -> list[str]:
    """Return the variable names assigned in ``.env.example``, in file order."""
    lines = (BASE_DIR / ".env.example").read_text(encoding="utf-8").splitlines()
    return [
        line.split("=", 1)[0].strip()
        for line in lines
        if "=" in line and not line.lstrip().startswith("#")
    ]


def _load_prod_settings(overrides: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """Load the prod settings in a fresh interpreter with ``overrides`` applied.

    A subprocess keeps the prod module's ``env.check_required()`` away from the
    registry this test run already populated.
    """
    child_env = {
        **os.environ,
        **overrides,
        "DJANGO_SETTINGS_MODULE": "config.settings.prod",
    }
    return subprocess.run(  # nosec B603  # fixed interpreter and arguments
        [
            sys.executable,
            "-c",
            "import django; from django.conf import settings; django.setup(); "
            "print('DEBUG', settings.DEBUG)",
        ],
        cwd=BASE_DIR,
        env=child_env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_tests_use_test_settings() -> None:
    """The test suite runs on the test settings module."""
    assert os.environ["DJANGO_SETTINGS_MODULE"] == "config.settings.test"


@pytest.mark.django_db
def test_database_is_postgresql() -> None:
    """Tests run against PostgreSQL, never SQLite."""
    assert connection.vendor == "postgresql"


def test_test_settings_do_not_need_redis() -> None:
    """The test settings swap the Redis cache for an in-memory one."""
    assert settings.CACHES["default"]["BACKEND"].endswith("LocMemCache")


def test_base_settings_configure_redis_from_url() -> None:
    """The base settings point the cache at ``REDIS_URL``."""
    base = importlib.import_module("config.settings.base")
    assert base.CACHES["default"]["BACKEND"].endswith("RedisCache")
    assert base.CACHES["default"]["LOCATION"] == base.REDIS_URL


def test_dev_settings_enable_debug_and_local_hosts() -> None:
    """The dev settings turn on DEBUG and serve the local host names."""
    dev = importlib.import_module("config.settings.dev")
    assert dev.DEBUG is True
    assert {"localhost", "127.0.0.1"} <= set(dev.ALLOWED_HOSTS)


def test_env_example_lists_every_registered_variable() -> None:
    """``.env.example`` names each registered variable exactly once."""
    names = _env_example_names()
    assert len(names) == len(set(names))
    assert set(names) == {var.name for var in env.variables}


def test_every_variable_has_a_description() -> None:
    """Each registered variable is documented for the configuration reference."""
    assert all(var.description.strip() for var in env.variables)


def test_prod_required_variables_are_flagged() -> None:
    """The variables prod cannot run without are marked as required."""
    flagged = {var.name for var in env.variables if var.required_in_prod}
    assert flagged == set(PROD_REQUIRED)


@pytest.mark.parametrize("missing", PROD_REQUIRED)
def test_prod_refuses_to_start_without_required_variable(missing: str) -> None:
    """Prod settings fail at startup and name the missing variable."""
    result = _load_prod_settings({**VALID_PROD_ENV, missing: ""})
    assert result.returncode != 0
    assert f"Missing required environment variables: {missing}" in result.stderr


def test_prod_names_all_missing_variables_at_once() -> None:
    """With nothing set, prod lists every missing variable in one error."""
    result = _load_prod_settings(dict.fromkeys(PROD_REQUIRED, ""))
    assert result.returncode != 0
    assert (
        "Missing required environment variables: "
        "SECRET_KEY, ALLOWED_HOSTS, DATABASE_URL, REDIS_URL"
    ) in result.stderr


def test_prod_starts_with_required_variables_and_disables_debug() -> None:
    """Prod settings load when every required variable is set, with DEBUG off."""
    result = _load_prod_settings(VALID_PROD_ENV)
    assert result.returncode == 0, result.stderr
    assert "DEBUG False" in result.stdout


def test_base_settings_use_the_database_task_backend() -> None:
    """Production-like settings run tasks through django-tasks-db on three queues."""
    base = importlib.import_module("config.settings.base")
    assert base.TASKS["default"]["BACKEND"] == "django_tasks_db.DatabaseBackend"
    assert base.TASKS["default"]["QUEUES"] == ["default", "sync", "locks"]
    assert "django_tasks_db" in base.INSTALLED_APPS


def test_every_queue_has_a_running_timeout() -> None:
    """The stale-task reaper knows a timeout for each configured queue."""
    assert set(settings.TASK_RUNNING_TIMEOUT_MINUTES) == set(settings.TASK_QUEUES)
