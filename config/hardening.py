"""Security hardening options that sit beside the ones ``APP_BASE_URL`` derives.

The admin path, the extra HSTS directives and the HTTPS redirect are opt-in or
configurable, so they are validated here and fail at startup with a message that
names the variable. See docs/security.md.
"""

import re
from dataclasses import dataclass

from django.core.exceptions import ImproperlyConfigured

DEFAULT_ADMIN_URL_PATH = "admin/"

# Letters, digits, hyphens, underscores and slashes between segments. Anything
# else would need escaping in a URL pattern or breaks the redirect to the login.
_ADMIN_PATH_RE = re.compile(r"^[A-Za-z0-9_-]+(/[A-Za-z0-9_-]+)*$")

# Smallest password the validators accept. Long enough to resist guessing,
# short enough for a phrase a friend can remember (the NIST floor is 8).
MIN_PASSWORD_LENGTH = 12


@dataclass(frozen=True, slots=True, kw_only=True)
class TransportHardening:
    """The HTTPS transport settings the host opted into."""

    secure_hsts_include_subdomains: bool
    secure_hsts_preload: bool
    secure_ssl_redirect: bool


def normalise_admin_url_path(raw: str) -> str:
    """Return ``raw`` as a URL prefix with no leading slash and one trailing slash.

    Raises:
        ImproperlyConfigured: If the path is empty or has characters other than
            letters, digits, hyphens, underscores and slashes between segments.
    """
    path = raw.strip().strip("/")
    if not path or not _ADMIN_PATH_RE.fullmatch(path):
        raise ImproperlyConfigured(
            f"ADMIN_URL_PATH is invalid: {raw!r} must be one or more segments "
            "of letters, digits, hyphens and underscores, such as "
            "'manage-7f3k/' (leading and trailing slashes are optional)"
        )
    return f"{path}/"


def derive_transport_hardening(
    *,
    secure: bool,
    hsts_seconds: int,
    include_subdomains: bool,
    preload: bool,
    ssl_redirect: bool,
) -> TransportHardening:
    """Validate the opt-in HTTPS settings against the site's scheme and HSTS age.

    Args:
        secure: Whether ``APP_BASE_URL`` uses https.
        hsts_seconds: The effective ``SECURE_HSTS_SECONDS``.
        include_subdomains: ``SECURE_HSTS_INCLUDE_SUBDOMAINS``.
        preload: ``SECURE_HSTS_PRELOAD``.
        ssl_redirect: ``SECURE_SSL_REDIRECT``.

    Raises:
        ImproperlyConfigured: If an HSTS directive is set while HSTS is off, or
            the redirect is set on an http site, where it would loop forever.
    """
    for name, value in (
        ("SECURE_HSTS_INCLUDE_SUBDOMAINS", include_subdomains),
        ("SECURE_HSTS_PRELOAD", preload),
    ):
        if value and hsts_seconds <= 0:
            raise ImproperlyConfigured(
                f"{name} is set but SECURE_HSTS_SECONDS is 0; "
                "the directive does nothing without HSTS"
            )
    if preload and not include_subdomains:
        raise ImproperlyConfigured(
            "SECURE_HSTS_PRELOAD needs SECURE_HSTS_INCLUDE_SUBDOMAINS, "
            "because the preload list rejects hosts without it"
        )
    if ssl_redirect and not secure:
        raise ImproperlyConfigured(
            "SECURE_SSL_REDIRECT is set but APP_BASE_URL uses http; "
            "every request would redirect to an https address that is not served"
        )
    return TransportHardening(
        secure_hsts_include_subdomains=include_subdomains,
        secure_hsts_preload=preload,
        secure_ssl_redirect=ssl_redirect,
    )
