"""Tests for ``config.database.database_from_url``."""

import pytest
from django.core.exceptions import ImproperlyConfigured

from config.database import database_from_url


def test_full_url_maps_to_django_settings() -> None:
    """Every URL part lands in the matching ``DATABASES`` key."""
    config = database_from_url(
        "postgresql://app:s%40cret@db.internal:6543/stats?sslmode=require",
        conn_max_age=60,
    )
    assert config == {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": "stats",
        "USER": "app",
        "PASSWORD": "s@cret",  # nosec B105  # parsed from a dummy test URL
        "HOST": "db.internal",
        "PORT": "6543",
        "CONN_MAX_AGE": 60,
        "CONN_HEALTH_CHECKS": True,
        "OPTIONS": {"sslmode": "require"},
    }


def test_minimal_url_leaves_optional_parts_blank() -> None:
    """Missing user, password and port become empty strings."""
    config = database_from_url("postgres://localhost/stats")
    assert (config["USER"], config["PASSWORD"], config["PORT"]) == ("", "", "")
    assert config["CONN_MAX_AGE"] == 0
    assert config["CONN_HEALTH_CHECKS"] is False


@pytest.mark.parametrize(
    "url", ["sqlite:///db.sqlite3", "mysql://u:p@h/d", "localhost/stats"]
)
def test_non_postgres_url_is_rejected(url: str) -> None:
    """Only PostgreSQL URLs are accepted; SQLite is never allowed."""
    with pytest.raises(ImproperlyConfigured, match="must use PostgreSQL"):
        database_from_url(url)


def test_rejection_does_not_leak_password() -> None:
    """The error for a wrong scheme does not include the URL's password."""
    with pytest.raises(ImproperlyConfigured) as excinfo:
        database_from_url("mysql://user:hunter2@host/db")
    assert "hunter2" not in str(excinfo.value)


def test_url_without_database_name_is_rejected() -> None:
    """A URL must name a database."""
    with pytest.raises(ImproperlyConfigured, match="must name a database"):
        database_from_url("postgres://user@localhost:5432/")
