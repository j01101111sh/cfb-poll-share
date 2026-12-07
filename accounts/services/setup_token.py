"""Issue, announce and check the one-time setup token."""

import contextlib
import logging
import os
import secrets
import sys
from pathlib import Path
from typing import TextIO

from django.conf import settings

from accounts.models import SetupToken

logger = logging.getLogger(__name__)

SETUP_PATH = "/setup/"
SETUP_FILE_NAME = "setup_token"
SETUP_FILE_MODE = 0o600


def ensure_token() -> str:
    """Return the current setup token, making one if none exists yet."""
    existing = SetupToken.objects.first()
    if existing is not None:
        return existing.token
    return SetupToken.objects.create(token=secrets.token_urlsafe(32)).token


def token_file_path() -> Path | None:
    """Return where the token file lives, or ``None`` if exporting is turned off."""
    if not settings.SETUP_TOKEN_FILE:
        return None
    return Path(settings.DATA_DIR) / SETUP_FILE_NAME


def write_token_file(token: str) -> Path | None:
    """Save ``token`` to ``DATA_DIR/setup_token`` with mode 0600; return the path.

    The file is built privately (0600 from creation, so there is no window where
    others can read it) and renamed into place, so readers never see a partial
    token and a stale file from an earlier database is replaced. Returns ``None``
    when exporting is off or the directory is not writable: the console banner
    still works, so this never stops startup.
    """
    path = token_file_path()
    if path is None:
        return None
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(8)}.tmp")
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor = os.open(
            temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, SETUP_FILE_MODE
        )
        try:
            # The umask can only remove bits, but set the mode explicitly anyway.
            os.fchmod(descriptor, SETUP_FILE_MODE)
            os.write(descriptor, f"{token}\n".encode("ascii"))
        finally:
            os.close(descriptor)
        temporary.replace(path)
    except OSError as error:
        with contextlib.suppress(OSError):
            temporary.unlink(missing_ok=True)
        logger.warning(
            "Could not write the setup token file %s: %s",
            path,
            error.strerror or type(error).__name__,
        )
        return None
    return path


def remove_token_file() -> None:
    """Delete the token file if there is one. Idempotent, never raises."""
    path = token_file_path()
    if path is None:
        return
    try:
        path.unlink(missing_ok=True)
    except OSError as error:
        logger.warning(
            "Could not remove the setup token file %s: %s",
            path,
            error.strerror or type(error).__name__,
        )


def discard_tokens() -> None:
    """Delete every setup token and the exported file. Idempotent."""
    SetupToken.objects.all().delete()
    remove_token_file()


def matches(stored: str, candidate: str) -> bool:
    """Compare two tokens in constant time."""
    return secrets.compare_digest(stored.encode(), candidate.strip().encode())


def announce(
    token: str, *, stream: TextIO | None = None, token_file: Path | None = None
) -> None:
    """Print the token and where to use it straight to stderr.

    ``token_file`` is where the token was also saved, if anywhere; its path (never
    its contents) is printed so the host can ``cat`` it.

    It bypasses ``logging`` on purpose: the redaction filter would mask a
    token, and this is the one place the host is meant to see it.
    """
    out = sys.stderr if stream is None else stream
    url = settings.APP_BASE_URL.rstrip("/") + SETUP_PATH
    file_line = (
        f" (Also saved to {token_file}, readable only by its owner.)\n"
        if token_file
        else ""
    )
    out.write(
        "\n"
        "========================================================================\n"
        " No admin account exists yet. To create the first one, open:\n"
        f"   {url}\n"
        " and enter this one-time setup token:\n"
        f"   {token}\n"
        f"{file_line}"
        " (Or set ADMIN_USERNAME and ADMIN_PASSWORD and restart.)\n"
        "========================================================================\n"
        "\n"
    )
    out.flush()
    logger.info("Setup token written to stderr; the first admin is still unclaimed")
