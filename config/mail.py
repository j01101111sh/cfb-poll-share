"""Turn an ``EMAIL_URL`` into a Django ``MAILERS`` entry."""

from typing import Any
from urllib.parse import unquote, urlsplit

from django.core.exceptions import ImproperlyConfigured

SMTP_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
CONSOLE_BACKEND = "django.core.mail.backends.console.EmailBackend"

# scheme -> (default port, implicit TLS, STARTTLS)
_SMTP_SCHEMES: dict[str, tuple[int, bool, bool]] = {
    "smtp": (587, False, True),
    "smtps": (465, True, False),
}


def mailers_from_url(url: str) -> dict[str, dict[str, Any]]:
    """Build the ``MAILERS`` setting from ``url``.

    ``smtp://user:pass@host:587`` connects in plain text and upgrades with
    STARTTLS. ``smtps://user:pass@host:465`` uses TLS from the first byte.
    An empty ``url`` means no mail server, so mail goes to the console log.

    Raises:
        ImproperlyConfigured: If the scheme is not ``smtp`` or ``smtps``, or no
            host is given.
    """
    if not url:
        return {"default": {"BACKEND": CONSOLE_BACKEND}}
    parts = urlsplit(url)
    if parts.scheme not in _SMTP_SCHEMES or parts.hostname is None:
        # The scheme alone is safe to show; the URL may hold a password.
        raise ImproperlyConfigured(
            "EMAIL_URL must look like smtp://user:pass@host:587 or "
            f"smtps://user:pass@host:465, not {parts.scheme or 'no scheme'!r}"
        )
    port, use_ssl, use_tls = _SMTP_SCHEMES[parts.scheme]
    return {
        "default": {
            "BACKEND": SMTP_BACKEND,
            "OPTIONS": {
                "host": parts.hostname,
                "port": parts.port or port,
                "username": unquote(parts.username or ""),
                "password": unquote(parts.password or ""),
                "use_ssl": use_ssl,
                "use_tls": use_tls,
                "timeout": 10,
            },
        },
    }
