"""Tests for ``config.mail.mailers_from_url``."""

import pytest
from django.core.exceptions import ImproperlyConfigured

from config.mail import CONSOLE_BACKEND, SMTP_BACKEND, mailers_from_url


def test_empty_url_logs_mail_to_the_console() -> None:
    """No server configured means the console backend."""
    assert mailers_from_url("") == {"default": {"BACKEND": CONSOLE_BACKEND}}


def test_smtp_url_uses_starttls_on_587() -> None:
    """``smtp://`` upgrades with STARTTLS and defaults the port."""
    options = mailers_from_url("smtp://user:p%40ss@mail.example.com")["default"][
        "OPTIONS"
    ]
    assert mailers_from_url("smtp://a@h")["default"]["BACKEND"] == SMTP_BACKEND
    assert options["host"] == "mail.example.com"
    assert options["port"] == 587
    assert options["username"] == "user"
    assert options["password"] == "p@ss"  # nosec B105  # parsed from a dummy URL
    assert options["use_tls"] is True
    assert options["use_ssl"] is False


def test_smtps_url_uses_implicit_tls_and_an_explicit_port() -> None:
    """``smtps://`` uses TLS from the first byte; a port in the URL wins."""
    default = mailers_from_url("smtps://u:p@h")["default"]["OPTIONS"]
    custom = mailers_from_url("smtps://u:p@h:2465")["default"]["OPTIONS"]
    assert default["port"] == 465
    assert default["use_ssl"] is True
    assert default["use_tls"] is False
    assert custom["port"] == 2465


@pytest.mark.parametrize("url", ["http://example.com", "smtp://", "not a url"])
def test_bad_urls_are_refused_without_echoing_them(url: str) -> None:
    """The error never repeats the URL, which may hold a password."""
    with pytest.raises(ImproperlyConfigured) as error:
        mailers_from_url(url)
    assert url not in str(error.value) or url == "smtp://"
