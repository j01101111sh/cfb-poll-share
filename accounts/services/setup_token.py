"""Issue, announce and check the one-time setup token."""

import logging
import secrets
import sys
from typing import TextIO

from django.conf import settings

from accounts.models import SetupToken

logger = logging.getLogger(__name__)

SETUP_PATH = "/setup/"


def ensure_token() -> str:
    """Return the current setup token, making one if none exists yet."""
    existing = SetupToken.objects.first()
    if existing is not None:
        return existing.token
    return SetupToken.objects.create(token=secrets.token_urlsafe(32)).token


def discard_tokens() -> None:
    """Delete every setup token. Idempotent."""
    SetupToken.objects.all().delete()


def matches(stored: str, candidate: str) -> bool:
    """Compare two tokens in constant time."""
    return secrets.compare_digest(stored.encode(), candidate.strip().encode())


def announce(token: str, *, stream: TextIO | None = None) -> None:
    """Print the token and where to use it straight to stderr.

    It bypasses ``logging`` on purpose: the redaction filter would mask a
    token, and this is the one place the host is meant to see it.
    """
    out = sys.stderr if stream is None else stream
    url = settings.APP_BASE_URL.rstrip("/") + SETUP_PATH
    out.write(
        "\n"
        "========================================================================\n"
        " No admin account exists yet. To create the first one, open:\n"
        f"   {url}\n"
        " and enter this one-time setup token:\n"
        f"   {token}\n"
        " (Or set ADMIN_USERNAME and ADMIN_PASSWORD and restart.)\n"
        "========================================================================\n"
        "\n"
    )
    out.flush()
    logger.info("Setup token written to stderr; the first admin is still unclaimed")
