"""Turn a ``DATABASE_URL`` into a Django ``DATABASES`` entry."""

from typing import TypedDict
from urllib.parse import parse_qsl, unquote, urlsplit

from django.core.exceptions import ImproperlyConfigured

POSTGRES_SCHEMES: frozenset[str] = frozenset({"postgres", "postgresql"})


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
