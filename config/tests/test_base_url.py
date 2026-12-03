"""Tests for the settings derived from ``APP_BASE_URL``."""

import os
import re
import subprocess  # nosec B404  # runs only this repo's own interpreter
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.test import Client, override_settings

from config.base_url import (
    HEALTH_CHECK_HOST,
    PROXY_SSL_HEADER,
    SiteSecurity,
    derive_site_security,
    normalise_host,
)

BASE_DIR = Path(settings.BASE_DIR)


@dataclass(frozen=True, slots=True, kw_only=True)
class Deployment:
    """One way of running the site and the settings it should produce."""

    name: str
    base_url: str
    extra_hosts: tuple[str, ...]
    expected: SiteSecurity


DEPLOYMENTS: tuple[Deployment, ...] = (
    Deployment(
        name="localhost",
        base_url="http://localhost:8000",
        extra_hosts=(),
        expected=SiteSecurity(
            allowed_hosts=["localhost", HEALTH_CHECK_HOST],
            csrf_trusted_origins=["http://localhost:8000"],
            secure_proxy_ssl_header=None,
            session_cookie_secure=False,
            csrf_cookie_secure=False,
            secure_hsts_seconds=0,
        ),
    ),
    Deployment(
        name="LAN IP with port and a local name",
        base_url="http://192.168.1.20:8000/",
        extra_hosts=("nas.local", "cfb.lan:8080"),
        expected=SiteSecurity(
            allowed_hosts=["192.168.1.20", "nas.local", "cfb.lan", HEALTH_CHECK_HOST],
            csrf_trusted_origins=[
                "http://192.168.1.20:8000",
                # No port given, so the same server's port applies.
                "http://nas.local:8000",
                "http://cfb.lan:8080",
            ],
            secure_proxy_ssl_header=None,
            session_cookie_secure=False,
            csrf_cookie_secure=False,
            secure_hsts_seconds=0,
        ),
    ),
    Deployment(
        name="Tailscale name over HTTPS",
        base_url="https://CFB.Example.ts.net",
        extra_hosts=("100.64.0.7",),
        expected=SiteSecurity(
            allowed_hosts=["cfb.example.ts.net", "100.64.0.7", HEALTH_CHECK_HOST],
            csrf_trusted_origins=[
                "https://cfb.example.ts.net",
                "https://100.64.0.7",
            ],
            secure_proxy_ssl_header=PROXY_SSL_HEADER,
            session_cookie_secure=True,
            csrf_cookie_secure=True,
            secure_hsts_seconds=0,
        ),
    ),
    Deployment(
        name="HTTPS behind Caddy or nginx, explicit default port",
        base_url="https://stats.example.com:443",
        extra_hosts=(),
        expected=SiteSecurity(
            allowed_hosts=["stats.example.com", HEALTH_CHECK_HOST],
            # Browsers omit the default port from Origin, so this must too.
            csrf_trusted_origins=["https://stats.example.com"],
            secure_proxy_ssl_header=PROXY_SSL_HEADER,
            session_cookie_secure=True,
            csrf_cookie_secure=True,
            secure_hsts_seconds=0,
        ),
    ),
    Deployment(
        name="IPv6 loopback",
        base_url="http://[::1]:8000",
        extra_hosts=("127.0.0.1",),
        expected=SiteSecurity(
            allowed_hosts=["[::1]", "127.0.0.1"],
            csrf_trusted_origins=["http://[::1]:8000", "http://127.0.0.1:8000"],
            secure_proxy_ssl_header=None,
            session_cookie_secure=False,
            csrf_cookie_secure=False,
            secure_hsts_seconds=0,
        ),
    ),
)


@pytest.mark.parametrize("deployment", DEPLOYMENTS, ids=lambda d: d.name)
def test_derives_settings_for_each_deployment(deployment: Deployment) -> None:
    """Each common deployment gets the right hosts, origins and cookie flags."""
    derived = derive_site_security(
        deployment.base_url, extra_hosts=deployment.extra_hosts
    )
    assert derived == deployment.expected


def test_direct_tls_turns_off_the_proxy_header() -> None:
    """Without a proxy to overwrite it, X-Forwarded-Proto must not be trusted."""
    derived = derive_site_security(
        "https://stats.example.com", trust_proxy_headers=False
    )
    assert derived.secure_proxy_ssl_header is None
    # Cookies stay secure: the site is still served over HTTPS.
    assert derived.session_cookie_secure
    assert derived.csrf_cookie_secure


def test_http_ignores_trust_proxy_headers() -> None:
    """An http site never trusts the proxy's scheme header."""
    derived = derive_site_security("http://localhost:8000", trust_proxy_headers=True)
    assert derived.secure_proxy_ssl_header is None


def test_hsts_is_off_unless_set() -> None:
    """HTTPS alone does not send HSTS."""
    assert derive_site_security("https://stats.example.com").secure_hsts_seconds == 0


def test_hsts_applies_to_https_when_set() -> None:
    """A set SECURE_HSTS_SECONDS passes through for an https site."""
    derived = derive_site_security("https://stats.example.com", hsts_seconds=3600)
    assert derived.secure_hsts_seconds == 3600


def test_hsts_with_http_fails() -> None:
    """HSTS on an http site is a mistake, so startup says so."""
    with pytest.raises(ImproperlyConfigured, match="SECURE_HSTS_SECONDS is set"):
        derive_site_security("http://192.168.1.20:8000", hsts_seconds=3600)


def test_negative_hsts_fails() -> None:
    """A negative HSTS age is rejected."""
    with pytest.raises(ImproperlyConfigured, match="must not be negative"):
        derive_site_security("https://stats.example.com", hsts_seconds=-1)


@pytest.mark.parametrize(
    ("base_url", "reason"),
    [
        ("https://stats.example.com/cfb", "sub-path is not supported"),
        ("https://stats.example.com/?x=1", "query string or fragment"),
        ("https://user:pw@stats.example.com", "user name or password"),
        ("ftp://stats.example.com", "http:// or https://"),
        ("stats.example.com", "http:// or https://"),
        ("http://:8000", "must name a host"),
        ("http://localhost:99999", "port must be a number"),
        ("http://*.example.com", "not a valid host name"),
        ("http://stats_web:8000", "not a valid host name"),
    ],
)
def test_invalid_base_url_fails_with_a_readable_error(
    base_url: str, reason: str
) -> None:
    """A base URL that cannot be the site root is rejected with its reason."""
    with pytest.raises(ImproperlyConfigured) as caught:
        derive_site_security(base_url)
    message = str(caught.value)
    assert message.startswith("APP_BASE_URL is invalid: ")
    assert reason in message


@pytest.mark.parametrize(
    "entry",
    ["https://lan.example", "lan.example/path", "*.example.com", "lan.example:x"],
)
def test_invalid_extra_host_fails(entry: str) -> None:
    """Extra hosts must be bare hosts with an optional port."""
    with pytest.raises(ImproperlyConfigured, match="EXTRA_ALLOWED_HOSTS is invalid"):
        derive_site_security("http://localhost:8000", extra_hosts=[entry])


def test_repeated_hosts_are_listed_once() -> None:
    """Listing the base host or the health-check host again adds nothing."""
    derived = derive_site_security(
        "http://localhost:8000", extra_hosts=["LOCALHOST", HEALTH_CHECK_HOST]
    )
    assert derived.allowed_hosts == ["localhost", HEALTH_CHECK_HOST]
    assert derived.csrf_trusted_origins == [
        "http://localhost:8000",
        f"http://{HEALTH_CHECK_HOST}:8000",
    ]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("Example.COM.", "example.com"), ("::1", "[::1]"), ("[fe80::1]", "[fe80::1]")],
)
def test_normalise_host(raw: str, expected: str) -> None:
    """Hosts are spelled the way Django compares them."""
    assert normalise_host(raw) == expected


def test_health_check_host_matches_the_dockerfile() -> None:
    """The host the image's HEALTHCHECK requests is the one always allowed."""
    dockerfile = (BASE_DIR / "Dockerfile").read_text(encoding="utf-8")
    match = re.search(r"urlopen\('http://([^:/]+)", dockerfile)
    assert match is not None
    assert match.group(1) == HEALTH_CHECK_HOST


def test_base_settings_use_the_derived_values() -> None:
    """The running settings come from APP_BASE_URL's default, localhost."""
    assert "localhost" in settings.ALLOWED_HOSTS
    assert HEALTH_CHECK_HOST in settings.ALLOWED_HOSTS
    assert "http://localhost:8000" in settings.CSRF_TRUSTED_ORIGINS
    assert settings.SESSION_COOKIE_SECURE is False
    assert settings.SECURE_HSTS_SECONDS == 0


def _prod_settings(
    overrides: dict[str, str], expression: str
) -> subprocess.CompletedProcess[str]:
    """Load prod settings in a fresh interpreter and print ``expression``."""
    child_env = {
        **os.environ,
        "SECRET_KEY": "test-only-not-secret",  # nosec B105  # dummy test value
        "DATABASE_URL": "postgres://u:p@db:5432/app",
        "REDIS_URL": "redis://cache:6379/0",
        "EXTRA_ALLOWED_HOSTS": "",
        "TRUST_PROXY_HEADERS": "",
        "SECURE_HSTS_SECONDS": "",
        **overrides,
        "DJANGO_SETTINGS_MODULE": "config.settings.prod",
    }
    return subprocess.run(  # nosec B603  # fixed interpreter and arguments
        [
            sys.executable,
            "-c",
            "import django; from django.conf import settings; django.setup(); "
            f"print({expression})",
        ],
        cwd=BASE_DIR,
        env=child_env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_prod_derives_secure_settings_from_an_https_base_url() -> None:
    """Prod behind a TLS proxy needs nothing but APP_BASE_URL."""
    result = _prod_settings(
        {"APP_BASE_URL": "https://stats.example.com"},
        "settings.ALLOWED_HOSTS, settings.CSRF_TRUSTED_ORIGINS, "
        "settings.SECURE_PROXY_SSL_HEADER, settings.SESSION_COOKIE_SECURE, "
        "settings.CSRF_COOKIE_SECURE, settings.SECURE_HSTS_SECONDS",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == (
        "['stats.example.com', '127.0.0.1'] ['https://stats.example.com'] "
        "('HTTP_X_FORWARDED_PROTO', 'https') True True 0"
    )


def test_prod_with_an_invalid_base_url_fails_at_startup() -> None:
    """A sub-path base URL stops prod with a message naming the problem."""
    result = _prod_settings({"APP_BASE_URL": "https://example.com/cfb"}, "1")
    assert result.returncode != 0
    assert "APP_BASE_URL is invalid: it must not include a path" in result.stderr


def test_prod_with_a_non_url_fails_at_startup() -> None:
    """A value that is not a URL at all is caught by the env reader."""
    result = _prod_settings({"APP_BASE_URL": "cfb.example.com"}, "1")
    assert result.returncode != 0
    assert "Environment variable APP_BASE_URL is invalid" in result.stderr


def _login_post_status(client: Client, origin: str, headers: dict[str, str]) -> int:
    """Fetch the admin login form, then post it with ``origin``; return the status.

    Any status but 403 means the CSRF check passed (a failed login re-renders).
    """
    client.get("/admin/login/", headers=headers)
    token = client.cookies["csrftoken"].value
    form = {
        "username": "nobody",
        "password": "wrong",  # nosec B105  # dummy test value
        "csrfmiddlewaretoken": token,
    }
    response = client.post(
        "/admin/login/",
        form,
        headers={**headers, "Origin": origin},
    )
    return response.status_code


BEHIND_PROXY = derive_site_security("https://stats.example.com")
ON_LAN = derive_site_security("http://192.168.1.20:8000", extra_hosts=["nas.local"])


@pytest.mark.django_db
@override_settings(
    ALLOWED_HOSTS=BEHIND_PROXY.allowed_hosts,
    CSRF_TRUSTED_ORIGINS=BEHIND_PROXY.csrf_trusted_origins,
    SECURE_PROXY_SSL_HEADER=BEHIND_PROXY.secure_proxy_ssl_header,
    CSRF_COOKIE_SECURE=BEHIND_PROXY.csrf_cookie_secure,
    SESSION_COOKIE_SECURE=BEHIND_PROXY.session_cookie_secure,
)
def test_login_form_posts_behind_a_tls_proxy() -> None:
    """Behind Caddy or nginx (plain HTTP inside), a login POST passes CSRF."""
    client = Client(enforce_csrf_checks=True)
    headers = {"Host": "stats.example.com", "X-Forwarded-Proto": "https"}
    assert _login_post_status(client, "https://stats.example.com", headers) == 200
    assert _login_post_status(client, "https://evil.example", headers) == 403


@pytest.mark.django_db
@override_settings(
    ALLOWED_HOSTS=ON_LAN.allowed_hosts,
    CSRF_TRUSTED_ORIGINS=ON_LAN.csrf_trusted_origins,
    SECURE_PROXY_SSL_HEADER=ON_LAN.secure_proxy_ssl_header,
    CSRF_COOKIE_SECURE=ON_LAN.csrf_cookie_secure,
    SESSION_COOKIE_SECURE=ON_LAN.session_cookie_secure,
)
def test_login_form_posts_over_plain_http_on_a_lan() -> None:
    """On a LAN IP or an extra local name, a login POST passes CSRF over http."""
    client = Client(enforce_csrf_checks=True)
    lan = {"Host": "192.168.1.20:8000"}
    assert _login_post_status(client, "http://192.168.1.20:8000", lan) == 200
    nas = {"Host": "nas.local:8000"}
    assert _login_post_status(client, "http://nas.local:8000", nas) == 200
    # A forged proxy header gains nothing on an http site.
    forged = {**lan, "X-Forwarded-Proto": "https"}
    assert _login_post_status(client, "https://192.168.1.20:8000", forged) == 403
