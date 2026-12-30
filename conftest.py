"""Project-wide pytest fixtures and plugins.

See ``docs/testing.md`` for how the suite is set up: PostgreSQL, no network,
factories, recorded CFBD responses, the frozen clock and task backends.
"""

import logging
from collections.abc import Callable, Generator
from datetime import datetime
from typing import Any

import pytest
import time_machine
from django.core.cache import cache
from pytest_django.fixtures import Settings

from config.runtime_settings import RUNTIME_SETTINGS
from core.tests.support.cfbd_fixtures import JSONValue, load_cfbd_fixture
from core.tests.support.clock import DEFAULT_FROZEN_AT, frozen_clock
from core.tests.support.layout import FRONTEND_MANIFEST
from core.tests.support.n_plus_one import fail_on_n_plus_one
from core.tests.support.task_backends import (
    DUMMY_BACKEND,
    default_backend,
    dummy_results,
)

pytest_plugins = ["core.tests.support.coverage_gate"]


# Variables a developer's shell or dev container may set that change what the
# tests see: the dev container turns syncs off and keeps generated keys in
# DATA_DIR, and CI sets none of them. Tests that need one set it themselves.
AMBIENT_ENV_VARS: tuple[str, ...] = (
    "DATA_DIR",
    "SECRET_KEY",
    "FIELD_ENCRYPTION_KEY",
    "SYNC_ENABLED",
    "CFBD_API_KEY",
    "APP_BASE_URL",
    "DEV_SEED_RELEASE",
    "DEV_SEED_TOKEN",
    "ADMIN_USERNAME",
    "ADMIN_PASSWORD",
)
# Every runtime setting reads the environment before the database, so a value a
# developer exports (FEATURE_GAME_EFFICIENCY, a call cap) would override what a
# test saves or expects as the default.
RUNTIME_SETTING_ENV_VARS: tuple[str, ...] = tuple(s.key for s in RUNTIME_SETTINGS)


@pytest.fixture(autouse=True)
def hermetic_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove ambient variables, in this process and in child processes it starts."""
    for name in (*AMBIENT_ENV_VARS, *RUNTIME_SETTING_ENV_VARS):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def player_stats_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """Switch player stats on, since the feature is off by default (#730).

    A test of the default or of the off state overrides it with ``setenv`` or
    ``delenv`` on ``FEATURE_PLAYER_STATS``.
    """
    monkeypatch.setenv("FEATURE_PLAYER_STATS", "true")


@pytest.fixture(autouse=True)
def restore_task_loggers() -> Generator[None]:
    """Undo the logger levels and handlers ``db_worker`` sets on its loggers.

    ``db_worker`` sets ``django.tasks`` to CRITICAL at verbosity 0 and never
    resets it, which silences that logger for every later test in the process.
    """
    names = ("django.tasks", "django_tasks_db")
    saved = {
        name: (logging.getLogger(name).level, list(logging.getLogger(name).handlers))
        for name in names
    }
    yield
    for name, (level, handlers) in saved.items():
        target = logging.getLogger(name)
        target.setLevel(level)
        target.handlers[:] = handlers


@pytest.fixture(autouse=True)
def clear_cache() -> Generator[None]:
    """Empty the cache around every test, so cached pages never leak between them."""
    cache.clear()
    yield
    cache.clear()


@pytest.fixture(autouse=True)
def no_n_plus_one() -> Generator[None]:
    """Fail the test when application code repeats a lazy query (django-zeal)."""
    with fail_on_n_plus_one():
        yield


@pytest.fixture
def cfbd_fixture() -> Callable[[str], JSONValue]:
    """Return a loader for recorded CFBD responses, by name without ``.json``."""
    return load_cfbd_fixture


@pytest.fixture
def frozen_now() -> Generator[datetime]:
    """Freeze the clock at ``DEFAULT_FROZEN_AT`` and yield that aware datetime."""
    with frozen_clock(DEFAULT_FROZEN_AT):
        yield DEFAULT_FROZEN_AT


@pytest.fixture
def clock() -> Generator[time_machine.Traveller]:
    """Freeze the clock at ``DEFAULT_FROZEN_AT`` and yield the traveller.

    Call ``clock.move_to(...)`` or ``clock.shift(...)`` to move time on.
    """
    with frozen_clock(DEFAULT_FROZEN_AT) as traveller:
        yield traveller


@pytest.fixture
def enqueued_tasks(settings: Settings) -> list[Any]:
    """Swap in ``DummyBackend`` and return the live list of enqueued tasks.

    Tasks run immediately by default in tests. Use this fixture when a test
    asserts on what was enqueued (task, arguments, ``run_after``) instead.
    """
    settings.TASKS = {
        "default": {"BACKEND": DUMMY_BACKEND, "QUEUES": settings.TASK_QUEUES}
    }
    return dummy_results(default_backend())


@pytest.fixture
def recorded_manifest(settings: Settings) -> None:
    """Point the ``frontend`` template tags at the recorded Vite manifest.

    Pages that extend the base layout then render without ``npm run build``.
    """
    settings.FRONTEND_MANIFEST_PATH = FRONTEND_MANIFEST
