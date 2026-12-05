"""Keep leaderboard pages in the Django cache until a sync changes the data.

A cached page is keyed by the whole query (season, sort, filters, qualifier,
page) and a per-season *data version*. ``sync_completed`` replaces the season's
version, so every page of that season misses once and is rebuilt, while other
seasons keep their entries. The version is a random token, never a counter: if
the cache loses the version but not the pages, a restarted counter could revive
a stale page, whereas a new token never matches an old key.

Status polling (``SyncRun.Kind.STATUS``) only moves kickoff and score fields,
which no leaderboard reads, so it leaves the cache alone. Pages are read and
built from the database only; nothing here calls CFBD.
"""

import hashlib
import logging
import secrets

from django.core.cache import cache

from stats.services.leaderboard import (
    LeaderboardPage,
    LeaderboardQuery,
    run_leaderboard,
)

logger = logging.getLogger(__name__)

CACHE_KEY_VERSION = 1
# Entries die with the data version; this only bounds how long a page can outlive a
# change the version cannot see, such as a stat definition edited by a deploy.
CACHE_TIMEOUT_SECONDS = 6 * 60 * 60


def _version_key(season: int) -> str:
    """Return the cache key that holds ``season``'s data version."""
    return f"leaderboard:v{CACHE_KEY_VERSION}:version:{season}"


def data_version(season: int) -> str:
    """Return the season's data version, creating one if the cache has none."""
    key = _version_key(season)
    token = cache.get(key)
    if isinstance(token, str):
        return token
    fresh = secrets.token_hex(8)
    # ``add`` keeps the first token when two requests race to create it.
    cache.add(key, fresh, None)
    stored = cache.get(key)
    return stored if isinstance(stored, str) else fresh


def invalidate_season(season: int) -> None:
    """Drop every cached leaderboard page of ``season`` by replacing its version."""
    cache.set(_version_key(season), secrets.token_hex(8), None)
    logger.info("Leaderboard cache invalidated for season %d", season)


def page_key(query: LeaderboardQuery, version: str) -> str:
    """Return the cache key for ``query`` at data ``version``."""
    # The dataclasses are frozen and hold only plain values, so repr is stable.
    digest = hashlib.sha256(repr(query).encode()).hexdigest()
    return f"leaderboard:v{CACHE_KEY_VERSION}:page:{query.season}:{version}:{digest}"


def cached_leaderboard(query: LeaderboardQuery) -> LeaderboardPage:
    """Return ``run_leaderboard(query)``, from the cache when the data is unchanged.

    A query that raises is never cached; the error reaches the caller each time.
    """
    key = page_key(query, data_version(query.season))
    hit = cache.get(key)
    if isinstance(hit, LeaderboardPage):
        logger.debug("Leaderboard cache hit for %s %d", query.entity, query.season)
        return hit
    page = run_leaderboard(query)
    cache.set(key, page, CACHE_TIMEOUT_SECONDS)
    return page
