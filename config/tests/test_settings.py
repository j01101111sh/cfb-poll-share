"""Tests for the split settings modules and the variables they register."""

import importlib
import os
import re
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
    "APP_BASE_URL",
    "DATABASE_URL",
    "REDIS_URL",
)
VALID_PROD_ENV: dict[str, str] = {
    "SECRET_KEY": "test-only-not-secret",  # nosec B105  # dummy test value
    "APP_BASE_URL": "https://stats.example.com",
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


def test_dev_settings_trust_localhost_origins_on_both_schemes() -> None:
    """Dev trusts localhost over http and https, as Codespaces forwarding needs."""
    dev = importlib.import_module("config.settings.dev")
    assert {"http://localhost:8000", "https://localhost:8000"} <= set(
        dev.CSRF_TRUSTED_ORIGINS
    )
    assert "https://[::1]:8000" in dev.CSRF_TRUSTED_ORIGINS


def test_dev_settings_trust_any_codespaces_address() -> None:
    """Dev trusts every ``*.github.dev`` address, whatever APP_BASE_URL says."""
    dev = importlib.import_module("config.settings.dev")
    assert "https://*.github.dev" in dev.CSRF_TRUSTED_ORIGINS
    assert ".github.dev" in dev.ALLOWED_HOSTS


def test_dev_trusted_origins_keep_base_origin_and_port() -> None:
    """The dev helper keeps the derived origin and uses the base URL's port."""
    from config.base_url import dev_trusted_origins

    base = "https://x-8000.app.github.dev"
    origins = dev_trusted_origins([base], base)
    assert origins[0] == base
    assert "https://localhost" in origins  # no port in the URL means 443
    assert len(origins) == len(set(origins))


def test_dev_trusted_origins_trust_dev_port_behind_forwarded_https_url() -> None:
    """A Codespace's https base URL still trusts ``http://localhost:8000``."""
    from config.base_url import dev_trusted_origins

    base = "https://x-8000.app.github.dev"
    origins = dev_trusted_origins([base], base)
    assert {"http://localhost:8000", "https://127.0.0.1:8000"} <= set(origins)


def test_prod_settings_do_not_trust_localhost_origins() -> None:
    """Prod trusts only the origin derived from APP_BASE_URL."""
    from config.base_url import derive_site_security

    origins = derive_site_security("https://stats.example.com").csrf_trusted_origins
    assert origins == ["https://stats.example.com"]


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
        "SECRET_KEY, APP_BASE_URL, DATABASE_URL, REDIS_URL"
    ) in result.stderr


def test_prod_starts_with_required_variables_and_disables_debug() -> None:
    """Prod settings load when every required variable is set, with DEBUG off."""
    result = _load_prod_settings(VALID_PROD_ENV)
    assert result.returncode == 0, result.stderr
    assert "DEBUG False" in result.stdout


def test_prod_uses_the_key_saved_in_data_dir(tmp_path: Path) -> None:
    """With SECRET_KEY unset, prod settings start on the key the entrypoint saved.

    This is the ``docker compose exec web python manage.py ...`` case, which
    does not inherit the environment the entrypoint exported.
    """
    (tmp_path / "secret_key").write_text("saved-by-the-entrypoint\n", encoding="ascii")
    child_env = {
        **os.environ,
        **VALID_PROD_ENV,
        "SECRET_KEY": "",  # nosec B105  # empty means unset
        "DATA_DIR": str(tmp_path),
        "DJANGO_SETTINGS_MODULE": "config.settings.prod",
    }
    result = subprocess.run(  # nosec B603  # fixed interpreter and arguments
        [
            sys.executable,
            "-c",
            "import django; from django.conf import settings; django.setup(); "
            "print(settings.SECRET_KEY == 'saved-by-the-entrypoint')",
        ],
        cwd=BASE_DIR,
        env=child_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "True"
    # Settings only read; they never generate the other key.
    assert not (tmp_path / "field_encryption_key").exists()


def test_base_settings_use_the_database_task_backend() -> None:
    """Production-like settings run tasks through django-tasks-db on three queues."""
    base = importlib.import_module("config.settings.base")
    assert base.TASKS["default"]["BACKEND"] == "django_tasks_db.DatabaseBackend"
    assert base.TASKS["default"]["QUEUES"] == ["default", "sync", "locks"]
    assert "django_tasks_db" in base.INSTALLED_APPS


def test_every_queue_has_a_running_timeout() -> None:
    """The stale-task reaper knows a timeout for each configured queue."""
    assert set(settings.TASK_RUNNING_TIMEOUT_MINUTES) == set(settings.TASK_QUEUES)


def test_env_example_mentions_every_compose_variable() -> None:
    """Each ``${NAME}`` the Compose files read is listed in ``.env.example``.

    Compose variables are not in the settings registry, so they appear there
    as commented-out ``# NAME=value`` lines.
    """
    text = (BASE_DIR / ".env.example").read_text(encoding="utf-8")
    documented = set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]*)=", text, re.MULTILINE))
    used: set[str] = set()
    for compose_file in BASE_DIR.glob("compose*.yaml"):
        # A single `$` starts a Compose substitution; `$$` is an escaped shell one.
        used |= set(
            re.findall(
                r"(?<!\$)\$\{([A-Z][A-Z0-9_]*)",
                compose_file.read_text(encoding="utf-8"),
            )
        )
    assert used
    assert used - documented == set()
