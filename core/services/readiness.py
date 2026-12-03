"""Readiness checks: can this instance serve real requests right now?

``/readyz`` runs these, and later the admin dashboard will too, so there is one
source of truth on health. Each check returns a result instead of raising, and
failures are logged at WARNING with the underlying error. Successes are logged
at DEBUG only, because Docker and Compose poll every few seconds.
"""

import logging
import secrets
from dataclasses import dataclass
from datetime import datetime

from django.conf import settings
from django.core.cache import caches
from django.db import DatabaseError, connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from core.services.heartbeat import last_heartbeat_at

logger = logging.getLogger(__name__)

# Key the cache check writes and reads back. Short-lived, so it never piles up.
CACHE_PROBE_KEY = "readyz:probe"
CACHE_PROBE_TIMEOUT_SECONDS = 10

DATABASE_SKIPPED_REASON = "skipped because the database is unavailable"


@dataclass(frozen=True, slots=True)
class CheckResult:
    """The outcome of one readiness check.

    ``reason`` is a short, public explanation for a failure. It goes into the
    unauthenticated ``/readyz`` response, so it never contains exception text,
    host names or credentials; those go to the log instead.
    """

    name: str
    ok: bool
    reason: str | None = None


def check_database() -> CheckResult:
    """Run ``SELECT 1`` on the default database."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except DatabaseError:
        logger.warning("Readiness: database check failed", exc_info=True)
        return CheckResult("database", ok=False, reason="database is unreachable")
    return CheckResult("database", ok=True)


def check_cache() -> CheckResult:
    """Write a random value to the default cache and read it back."""
    value = secrets.token_hex(8)
    cache = caches["default"]
    try:
        cache.set(CACHE_PROBE_KEY, value, timeout=CACHE_PROBE_TIMEOUT_SECONDS)
        read_back = cache.get(CACHE_PROBE_KEY)
    # Each cache backend raises its own client errors (redis-py, pymemcache, ...).
    except Exception:  # any backend error means the cache is down
        logger.warning("Readiness: cache check failed", exc_info=True)
        return CheckResult("cache", ok=False, reason="cache is unreachable")
    if read_back != value:
        logger.warning("Readiness: cache returned a different value than written")
        return CheckResult("cache", ok=False, reason="cache did not keep a value")
    return CheckResult("cache", ok=True)


def unapplied_migration_count() -> int:
    """Return how many known migrations are not applied to the default database."""
    executor = MigrationExecutor(connection)
    plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
    return len(plan)


def check_migrations() -> CheckResult:
    """Fail while any migration is unapplied, for example mid-deploy."""
    try:
        count = unapplied_migration_count()
    except DatabaseError:
        logger.warning("Readiness: migration check failed", exc_info=True)
        return CheckResult(
            "migrations", ok=False, reason="could not read applied migrations"
        )
    if count:
        logger.warning("Readiness: %d unapplied migrations", count)
        return CheckResult(
            "migrations", ok=False, reason=f"{count} unapplied migration(s)"
        )
    return CheckResult("migrations", ok=True)


def check_worker_heartbeat(now: datetime, max_age_seconds: int) -> CheckResult:
    """Fail unless some task worker sent a heartbeat in the last ``max_age_seconds``.

    Args:
        now: The current time, aware UTC.
        max_age_seconds: The oldest heartbeat that still counts as alive.
    """
    try:
        last = last_heartbeat_at()
    except DatabaseError:
        logger.warning("Readiness: heartbeat check failed", exc_info=True)
        return CheckResult("worker", ok=False, reason="could not read heartbeats")
    if last is None:
        logger.warning("Readiness: no worker heartbeat recorded yet")
        return CheckResult("worker", ok=False, reason="no worker heartbeat yet")
    age_seconds = int((now - last).total_seconds())
    if age_seconds > max_age_seconds:
        logger.warning(
            "Readiness: last worker heartbeat is %d s old (limit %d s)",
            age_seconds,
            max_age_seconds,
        )
        return CheckResult(
            "worker",
            ok=False,
            reason=f"last worker heartbeat {age_seconds} s ago "
            f"(limit {max_age_seconds} s)",
        )
    return CheckResult("worker", ok=True)


def run_readiness_checks(now: datetime | None = None) -> list[CheckResult]:
    """Run every readiness check and return the results in a stable order.

    The migration and heartbeat checks need the database, so when it is down
    they are reported as failed without being run, instead of each timing out.

    Args:
        now: The current time; defaults to ``timezone.now()``.
    """
    now = timezone.now() if now is None else now
    database = check_database()
    results = [database, check_cache()]
    if database.ok:
        results.append(check_migrations())
        results.append(
            check_worker_heartbeat(now, settings.WORKER_HEARTBEAT_MAX_AGE_SECONDS)
        )
    else:
        results.extend(
            CheckResult(name, ok=False, reason=DATABASE_SKIPPED_REASON)
            for name in ("migrations", "worker")
        )
    if all(result.ok for result in results):
        logger.debug("Readiness: all checks passed")
    return results
