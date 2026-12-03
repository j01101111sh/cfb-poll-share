"""Prepare the database before a container role starts (see docs/docker.md).

The container entrypoint (``config.entrypoint``) calls :func:`prepare_database`
once per start, for every role. It waits for PostgreSQL, then migrates and runs
the startup hooks while holding a PostgreSQL advisory lock, so containers that
start together take turns and only the first one has anything to apply.
"""

import logging
import time
from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from typing import Protocol

from django.conf import settings
from django.core.management import call_command
from django.db import DEFAULT_DB_ALIAS, OperationalError, connections
from django.db.backends.base.base import BaseDatabaseWrapper
from django.utils.module_loading import import_string

logger = logging.getLogger(__name__)

# The key of the session-level advisory lock that serialises database
# preparation. Any fixed bigint works; this one is the ASCII bytes "cfbprep\0"
# so it is easy to spot in pg_locks. Nothing else in the project may use it.
PREPARE_LOCK_KEY = int.from_bytes(b"cfbprep\x00", "big")

# Backoff between connection attempts: start small, double, cap at a few seconds.
FIRST_RETRY_DELAY_SECONDS = 0.5
MAX_RETRY_DELAY_SECONDS = 5.0

# Whatever a hook returns is ignored.
type StartupHook = Callable[[], object]


class DatabaseUnavailableError(Exception):
    """PostgreSQL did not accept a connection before the wait ran out."""


class _Connectable(Protocol):
    """The part of a database connection that :func:`wait_for_database` uses."""

    def ensure_connection(self) -> None:
        """Open the connection if it is not already open."""
        ...

    def close(self) -> None:
        """Close the connection."""
        ...


def wait_for_database(
    timeout_seconds: float,
    *,
    connection: _Connectable | None = None,
    sleep: Callable[[float], None] = time.sleep,
    monotonic: Callable[[], float] = time.monotonic,
) -> int:
    """Block until the database accepts a connection, with exponential backoff.

    Args:
        timeout_seconds: Give up once this many seconds have passed.
        connection: The connection to try; the default database's by default.
        sleep: Waits between attempts (replaceable in tests).
        monotonic: The clock that measures the timeout (replaceable in tests).

    Returns:
        How many attempts it took.

    Raises:
        DatabaseUnavailableError: If no attempt succeeded within the timeout.
    """
    target: _Connectable = (
        connections[DEFAULT_DB_ALIAS] if connection is None else connection
    )
    deadline = monotonic() + timeout_seconds
    delay = FIRST_RETRY_DELAY_SECONDS
    attempt = 0
    while True:
        attempt += 1
        try:
            target.ensure_connection()
        except OperationalError as error:
            # A half-open connection would be reused by the next attempt.
            target.close()
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise DatabaseUnavailableError(
                    f"PostgreSQL did not accept a connection within "
                    f"{timeout_seconds:g} seconds ({attempt} attempts)"
                ) from error
            # The message names the failure, never the connection URL.
            logger.warning(
                "PostgreSQL is not ready (attempt %d, %s); retrying in %.1f s",
                attempt,
                type(error).__name__,
                min(delay, remaining),
            )
            sleep(min(delay, remaining))
            delay = min(delay * 2, MAX_RETRY_DELAY_SECONDS)
        else:
            logger.info("PostgreSQL accepted a connection after %d attempt(s)", attempt)
            return attempt


@contextmanager
def advisory_lock(
    key: int = PREPARE_LOCK_KEY, *, alias: str = DEFAULT_DB_ALIAS
) -> Generator[None]:
    """Hold a session-level PostgreSQL advisory lock for the ``with`` block.

    Another process asking for the same key waits until this one releases it.
    If this process dies, PostgreSQL releases the lock with its session.
    """
    connection: BaseDatabaseWrapper = connections[alias]
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", [key])
        row = cursor.fetchone()
        if row is None or not row[0]:
            logger.info("Another container is preparing the database; waiting")
            cursor.execute("SELECT pg_advisory_lock(%s)", [key])
    try:
        yield
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(%s)", [key])


def load_startup_hooks(paths: Sequence[str]) -> list[StartupHook]:
    """Import each dotted path in ``paths`` and return the callables, in order.

    Raises:
        TypeError: If a path names something that cannot be called.
    """
    hooks: list[StartupHook] = []
    for path in paths:
        hook: object = import_string(path)
        if not callable(hook):
            raise TypeError(f"Startup hook {path} is not callable")
        hooks.append(hook)
    return hooks


def run_startup_hooks(paths: Sequence[str]) -> None:
    """Run the hooks named in ``paths`` one after another.

    Every hook must be idempotent: it runs on every container start.
    """
    for path, hook in zip(paths, load_startup_hooks(paths), strict=True):
        logger.info("Running startup hook %s", path)
        hook()


def migrate() -> None:
    """Apply every unapplied migration without prompting."""
    call_command("migrate", interactive=False, verbosity=1)


def prepare_database(wait_seconds: float) -> None:
    """Wait for PostgreSQL, then migrate and run the startup hooks under the lock.

    Raises:
        DatabaseUnavailableError: If PostgreSQL is not reachable in time.
    """
    wait_for_database(wait_seconds)
    with advisory_lock():
        migrate()
        run_startup_hooks(settings.STARTUP_HOOKS)
    logger.info("Database is ready")
