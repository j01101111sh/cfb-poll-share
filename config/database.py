"""Turn a ``DATABASE_URL`` into a Django ``DATABASES`` entry."""

import logging
import socket
from collections.abc import Callable
from typing import TypedDict
from urllib.parse import parse_qsl, unquote, urlsplit

from django.core.exceptions import ImproperlyConfigured

logger = logging.getLogger(__name__)

POSTGRES_SCHEMES: frozenset[str] = frozenset({"postgres", "postgresql"})
DEFAULT_POSTGRES_PORT = 5432


class DatabaseConfig(TypedDict):
    """The keys of a Django ``DATABASES`` entry that this project sets."""

    ENGINE: str
    NAME: str
    USER: str
    PASSWORD: str
    HOST: str
    PORT: str
    CONN_MAX_AGE: int
    CONN_HEALTH_CHECKS: bool
    OPTIONS: dict[str, str]


def database_from_url(url: str, *, conn_max_age: int = 0) -> DatabaseConfig:
    """Build a PostgreSQL ``DATABASES`` entry from ``url``.

    Query parameters (for example ``?sslmode=require``) become driver ``OPTIONS``.

    Args:
        url: A ``postgres://`` or ``postgresql://`` URL that names a database.
        conn_max_age: Seconds to keep a connection open; 0 closes it per request.

    Raises:
        ImproperlyConfigured: If the URL is not PostgreSQL or names no database.
    """
    parts = urlsplit(url)
    if parts.scheme not in POSTGRES_SCHEMES:
        # The scheme alone is safe to show; the URL may hold a password.
        raise ImproperlyConfigured(
            f"DATABASE_URL must use PostgreSQL, not {parts.scheme or 'no scheme'!r}"
        )
    name = unquote(parts.path.removeprefix("/"))
    if not name:
        raise ImproperlyConfigured("DATABASE_URL must name a database")
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": name,
        "USER": unquote(parts.username or ""),
        "PASSWORD": unquote(parts.password or ""),
        "HOST": parts.hostname or "",
        "PORT": str(parts.port or ""),
        "CONN_MAX_AGE": conn_max_age,
        "CONN_HEALTH_CHECKS": conn_max_age > 0,
        "OPTIONS": dict(parse_qsl(parts.query)),
    }


def resolve_addresses(host: str, port: int) -> list[str]:
    """Return the IP addresses ``host`` resolves to for a TCP connection."""
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [str(info[4][0]) for info in infos]


def pin_host_address(
    config: DatabaseConfig,
    *,
    resolve: Callable[[str, int], list[str]] = resolve_addresses,
) -> DatabaseConfig:
    """Return ``config`` with the host name resolved once, up front.

    psycopg looks up ``HOST`` with ``socket.getaddrinfo`` on every connect
    unless the ``hostaddr`` option is set. The test suite blocks DNS, so the
    test settings resolve the database host while loading and pass the address
    as ``hostaddr``. libpq still uses ``HOST`` for authentication and TLS.

    Unix socket paths, IP addresses and configs that already set ``hostaddr``
    are returned unchanged, as is the config when the lookup fails, so the
    connection error surfaces later with libpq's own message.
    """
    host = config["HOST"]
    if not host or host.startswith("/") or "hostaddr" in config["OPTIONS"]:
        return config
    port = int(config["PORT"] or DEFAULT_POSTGRES_PORT)
    try:
        addresses = resolve(host, port)
    except OSError:
        logger.warning("Could not resolve database host %s", host)
        return config
    if not addresses:
        return config
    pinned = config.copy()
    pinned["OPTIONS"] = {**config["OPTIONS"], "hostaddr": addresses[0]}
    return pinned
