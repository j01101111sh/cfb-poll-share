"""Tests for ``config.database.database_from_url``."""

import socket

import pytest
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from config.database import (
    DatabaseConfig,
    database_from_url,
    pin_host_address,
    resolve_addresses,
)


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


def _config(host: str, options: dict[str, str] | None = None) -> DatabaseConfig:
    """Return a ``DATABASES`` entry for ``host`` on port 5432."""
    config = database_from_url(f"postgres://u:p@{host}:5432/stats", conn_max_age=0)
    config["OPTIONS"] = options or {}
    return config


def test_pin_host_address_sets_hostaddr() -> None:
    """A host name is resolved once and passed to libpq as ``hostaddr``."""
    calls: list[tuple[str, int]] = []

    def fake_resolve(host: str, port: int) -> list[str]:
        """Record the lookup and return a fixed address."""
        calls.append((host, port))
        return ["10.0.0.5", "10.0.0.6"]

    pinned = pin_host_address(_config("db"), resolve=fake_resolve)
    assert pinned["OPTIONS"] == {"hostaddr": "10.0.0.5"}
    assert pinned["HOST"] == "db"
    assert calls == [("db", 5432)]


def test_pin_host_address_keeps_existing_options() -> None:
    """Other driver options survive pinning."""
    pinned = pin_host_address(
        _config("db", {"sslmode": "require"}), resolve=lambda _h, _p: ["10.0.0.5"]
    )
    assert pinned["OPTIONS"] == {"sslmode": "require", "hostaddr": "10.0.0.5"}


def test_pin_host_address_defaults_the_port() -> None:
    """A URL without a port resolves against PostgreSQL's default port."""
    seen: list[int] = []

    def fake_resolve(_host: str, port: int) -> list[str]:
        """Record the port and return a fixed address."""
        seen.append(port)
        return ["10.0.0.5"]

    pin_host_address(database_from_url("postgres://db/stats"), resolve=fake_resolve)
    assert seen == [5432]


@pytest.mark.parametrize(
    ("host", "options"),
    [
        ("", {}),
        ("/var/run/postgresql", {}),
        ("db", {"hostaddr": "10.0.0.9"}),
    ],
)
def test_pin_host_address_leaves_some_configs_alone(
    host: str, options: dict[str, str]
) -> None:
    """Unix sockets, empty hosts and an explicit ``hostaddr`` need no lookup."""

    def fail(_host: str, _port: int) -> list[str]:
        """Fail the test if a lookup happens."""
        raise AssertionError("no lookup expected")

    config = _config("db", options) if host == "db" else _config("db")
    config["HOST"] = host
    assert pin_host_address(config, resolve=fail) == config


def test_pin_host_address_survives_failed_lookups(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A lookup error leaves the config unchanged and logs a warning."""

    def broken(_host: str, _port: int) -> list[str]:
        """Simulate an unknown host."""
        raise socket.gaierror("unknown host")

    config = _config("nowhere")
    assert pin_host_address(config, resolve=broken) == config
    assert "nowhere" in caplog.text


def test_pin_host_address_ignores_empty_results() -> None:
    """A lookup that returns nothing leaves the config unchanged."""
    config = _config("db")
    assert pin_host_address(config, resolve=lambda _h, _p: []) == config


def test_resolve_addresses_uses_getaddrinfo(monkeypatch: pytest.MonkeyPatch) -> None:
    """``resolve_addresses`` returns the IPs from ``socket.getaddrinfo``."""

    def fake_getaddrinfo(
        host: str, port: int, **_kwargs: object
    ) -> list[tuple[object, object, object, str, tuple[str, int]]]:
        """Return one IPv4 and one IPv6 answer."""
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", port)),
            (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("::1", port)),
        ]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    assert resolve_addresses("db", 5432) == ["10.0.0.5", "::1"]


def test_test_settings_pin_the_database_host() -> None:
    """The test settings resolve a named database host ahead of time."""
    database = settings.DATABASES["default"]
    if database["HOST"] and not database["HOST"].startswith("/"):
        assert "hostaddr" in database["OPTIONS"]
