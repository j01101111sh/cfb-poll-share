"""A non-blocking PostgreSQL advisory lock that allows one sync at a time."""

import logging
from collections.abc import Generator
from contextlib import contextmanager

from django.db import DEFAULT_DB_ALIAS, connections

logger = logging.getLogger(__name__)

# Distinct from the startup lock in ``core.services.startup``.
SYNC_LOCK_KEY = int.from_bytes(b"cfbsync\x00", "big")


class SyncAlreadyRunningError(Exception):
    """Another process holds the sync lock."""


@contextmanager
def sync_lock(*, alias: str = DEFAULT_DB_ALIAS) -> Generator[None]:
    """Hold the sync lock for the ``with`` block, or fail at once.

    The lock belongs to the database session, so PostgreSQL releases it if the
    process dies.

    Raises:
        SyncAlreadyRunningError: If another session already holds the lock.
    """
    connection = connections[alias]
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", [SYNC_LOCK_KEY])
        row = cursor.fetchone()
    if row is None or not row[0]:
        raise SyncAlreadyRunningError("Another sync is already running")
    try:
        yield
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(%s)", [SYNC_LOCK_KEY])
