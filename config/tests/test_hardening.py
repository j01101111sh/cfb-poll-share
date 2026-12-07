"""Tests for the security hardening settings (E3-04)."""

import json
import os
import subprocess  # nosec B404  # runs only this repo's own interpreter
import sys
from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.test import Client
from django.urls import reverse

from config.hardening import (
    MIN_PASSWORD_LENGTH,
    derive_transport_hardening,
    normalise_admin_url_path,
)

BASE_DIR = Path(settings.BASE_DIR)

# A key that passes Django's strength check (50+ characters, 5+ distinct).
STRONG_KEY = "ci-only-deploy-check-key-9f2b7d41c6e84a05b3d8e17f6a2c90d5b4e3f1a87c6d5e2f"

HTTPS_HARDENED: dict[str, str] = {
    "APP_BASE_URL": "https://cfb.example.com",
    "SECURE_HSTS_SECONDS": "31536000",
    "SECURE_HSTS_INCLUDE_SUBDOMAINS": "true",
    "SECURE_HSTS_PRELOAD": "true",
    "SECURE_SSL_REDIRECT": "true",
}

# What `check --deploy` still says for a plain-HTTP LAN install. Each id is
# explained in docs/security.md, and none is silenced in settings.
HTTP_LAN_WARNINGS = {
    "security.W004",  # no HSTS: not meaningful over http
    "security.W008",  # no HTTPS redirect: there is no HTTPS
    "security.W012",  # session cookie not secure: it would never be sent
    "security.W016",  # CSRF cookie not secure: same reason
}


def _deploy_check_ids(overrides: dict[str, str]) -> list[str]:
    """Run the deployment checks on the prod settings and return the issue ids."""
    child_env = {
        **os.environ,
        "SECRET_KEY": STRONG_KEY,
        "DATABASE_URL": "postgres://u:p@db:5432/app",
        "REDIS_URL": "redis://cache:6379/0",
        "EXTRA_ALLOWED_HOSTS": "",
        "TRUST_PROXY_HEADERS": "",
        "SECURE_HSTS_SECONDS": "",
        "SECURE_HSTS_INCLUDE_SUBDOMAINS": "",
        "SECURE_HSTS_PRELOAD": "",
        "SECURE_SSL_REDIRECT": "",
        **overrides,
        "DJANGO_SETTINGS_MODULE": "config.settings.prod",
    }
    code = (
        "import django, json; django.setup(); "
        "from django.core.checks import run_checks; "
        "print(json.dumps([m.id for m in run_checks(include_deployment_checks=True)]))"
    )
    result = subprocess.run(  # nosec B603  # fixed interpreter and arguments
        [sys.executable, "-c", code],
        cwd=BASE_DIR,
        env=child_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    ids = json.loads(result.stdout.splitlines()[-1])
    assert isinstance(ids, list)
    return [str(check_id) for check_id in ids]


def test_deploy_check_is_clean_with_every_https_setting_on() -> None:
    """A fully hardened HTTPS install has no deployment warnings or errors."""
    assert _deploy_check_ids(HTTPS_HARDENED) == []


def test_deploy_check_on_http_lan_reports_only_documented_warnings() -> None:
    """A plain-HTTP install is left with the four warnings that cannot apply."""
    ids = _deploy_check_ids({"APP_BASE_URL": "http://192.168.1.20:8000"})
    assert set(ids) == HTTP_LAN_WARNINGS


def test_https_defaults_leave_only_the_opt_in_warnings() -> None:
    """Without the opt-ins, HTTPS reports exactly the settings left to the host."""
    ids = _deploy_check_ids({"APP_BASE_URL": "https://cfb.example.com"})
    assert set(ids) == {"security.W004", "security.W008"}


def test_nothing_is_silenced_globally() -> None:
    """The settings never hide a system check."""
    assert getattr(settings, "SILENCED_SYSTEM_CHECKS", []) == []


def test_security_headers_are_explicit() -> None:
    """The three response headers are set to their strict values."""
    assert settings.SECURE_REFERRER_POLICY == "same-origin"
    assert settings.SECURE_CONTENT_TYPE_NOSNIFF is True
    assert settings.SECURE_CROSS_ORIGIN_OPENER_POLICY == "same-origin"


@pytest.mark.django_db
@pytest.mark.usefixtures("recorded_manifest")
def test_responses_carry_the_security_headers() -> None:
    """A real response has Referrer-Policy, nosniff and COOP headers."""
    response = Client().get("/", HTTP_HOST="localhost")
    assert response["Referrer-Policy"] == "same-origin"
    assert response["X-Content-Type-Options"] == "nosniff"
    assert response["Cross-Origin-Opener-Policy"] == "same-origin"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("admin/", "admin/"),
        ("admin", "admin/"),
        ("/manage-7f3k/", "manage-7f3k/"),
        ("  ops/panel  ", "ops/panel/"),
        ("a_b-c/d", "a_b-c/d/"),
    ],
)
def test_admin_path_is_normalised(raw: str, expected: str) -> None:
    """The admin path gets no leading slash and one trailing slash."""
    assert normalise_admin_url_path(raw) == expected


@pytest.mark.parametrize("raw", ["", "/", "   ", "a b", "a//b", "a?b", "adm.in", "é"])
def test_bad_admin_path_fails_at_startup(raw: str) -> None:
    """An empty path or odd characters are rejected with the variable's name."""
    with pytest.raises(ImproperlyConfigured, match="ADMIN_URL_PATH is invalid"):
        normalise_admin_url_path(raw)


def test_admin_is_served_at_the_configured_path() -> None:
    """The admin URL reverses to ADMIN_URL_PATH, which defaults to admin/."""
    assert reverse("admin:index") == f"/{settings.ADMIN_URL_PATH}"
    assert settings.ADMIN_URL_PATH == "admin/"


def test_admin_path_comes_from_the_environment() -> None:
    """ADMIN_URL_PATH moves the admin, and the old path stops being the admin."""
    child_env = {
        **os.environ,
        "SECRET_KEY": STRONG_KEY,
        "DATABASE_URL": "postgres://u:p@db:5432/app",
        "REDIS_URL": "redis://cache:6379/0",
        "APP_BASE_URL": "https://cfb.example.com",
        "ADMIN_URL_PATH": "/manage-7f3k",
        "DJANGO_SETTINGS_MODULE": "config.settings.prod",
    }
    code = (
        "import django; django.setup(); from django.urls import reverse; "
        "print(reverse('admin:index'))"
    )
    result = subprocess.run(  # nosec B603  # fixed interpreter and arguments
        [sys.executable, "-c", code],
        cwd=BASE_DIR,
        env=child_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.stdout.strip() == "/manage-7f3k/", result.stderr


def test_short_passwords_are_rejected() -> None:
    """A password under the minimum length fails validation."""
    too_short = "Xk9!" * ((MIN_PASSWORD_LENGTH - 1) // 4) + "Xk9"
    assert len(too_short) < MIN_PASSWORD_LENGTH
    with pytest.raises(ValidationError) as caught:
        validate_password(too_short)
    assert "password_too_short" in {
        error.code for error in caught.value.error_list or []
    }


def test_a_long_unusual_password_is_accepted() -> None:
    """A password at the minimum length that is not common or numeric passes."""
    validate_password("tailgate-umpire-9")


def test_password_validators_are_all_on() -> None:
    """Similarity, length, common-password and numeric validators are enabled."""
    names = {
        entry["NAME"].rsplit(".", 1)[-1] for entry in settings.AUTH_PASSWORD_VALIDATORS
    }
    assert names == {
        "UserAttributeSimilarityValidator",
        "MinimumLengthValidator",
        "CommonPasswordValidator",
        "NumericPasswordValidator",
    }


def test_transport_defaults_are_off() -> None:
    """Nothing opt-in is on unless the host asks."""
    hardening = derive_transport_hardening(
        secure=True,
        hsts_seconds=0,
        include_subdomains=False,
        preload=False,
        ssl_redirect=False,
    )
    assert not hardening.secure_hsts_include_subdomains
    assert not hardening.secure_hsts_preload
    assert not hardening.secure_ssl_redirect


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        (
            {"hsts_seconds": 0, "include_subdomains": True},
            "SECURE_HSTS_INCLUDE_SUBDOMAINS is set but SECURE_HSTS_SECONDS is 0",
        ),
        (
            {"hsts_seconds": 0, "preload": True, "include_subdomains": True},
            "SECURE_HSTS_INCLUDE_SUBDOMAINS is set but SECURE_HSTS_SECONDS is 0",
        ),
        (
            {"hsts_seconds": 3600, "preload": True},
            "SECURE_HSTS_PRELOAD needs SECURE_HSTS_INCLUDE_SUBDOMAINS",
        ),
        (
            {"secure": False, "ssl_redirect": True},
            "SECURE_SSL_REDIRECT is set but APP_BASE_URL uses http",
        ),
    ],
)
def test_inconsistent_transport_options_fail(
    kwargs: dict[str, object], message: str
) -> None:
    """Options that would do nothing or loop are rejected, naming the variable."""
    options: dict[str, object] = {
        "secure": True,
        "hsts_seconds": 0,
        "include_subdomains": False,
        "preload": False,
        "ssl_redirect": False,
        **kwargs,
    }
    with pytest.raises(ImproperlyConfigured, match=message):
        derive_transport_hardening(**options)


def test_preload_with_subdomains_and_hsts_is_accepted() -> None:
    """The full HSTS set passes through unchanged."""
    hardening = derive_transport_hardening(
        secure=True,
        hsts_seconds=31536000,
        include_subdomains=True,
        preload=True,
        ssl_redirect=True,
    )
    assert hardening.secure_hsts_preload
    assert hardening.secure_ssl_redirect
