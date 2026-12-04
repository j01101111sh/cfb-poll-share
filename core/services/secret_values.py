"""Encrypt and decrypt secret values stored in the database.

Secret runtime settings (such as ``CFBD_API_KEY``) are stored as Fernet tokens
made with ``FIELD_ENCRYPTION_KEY``. Losing or changing that key makes saved
values unreadable; ``decrypt`` then raises ``SecretDecryptionError``.
"""

import logging

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

logger = logging.getLogger(__name__)

# How many trailing characters ``mask`` reveals, only for long enough secrets.
_VISIBLE_TAIL = 4
_MIN_LENGTH_TO_REVEAL_TAIL = 16
MASK_PREFIX = "••••••••"


class SecretDecryptionError(Exception):
    """Raised when a stored secret cannot be decrypted with the current key."""


def _fernet() -> Fernet:
    """Return the cipher for ``FIELD_ENCRYPTION_KEY``.

    Raises:
        ImproperlyConfigured: If the key is missing or not a valid Fernet key.
    """
    key = str(settings.FIELD_ENCRYPTION_KEY)
    if not key:
        raise ImproperlyConfigured("FIELD_ENCRYPTION_KEY is not set")
    try:
        return Fernet(key.encode())
    except ValueError:
        raise ImproperlyConfigured(
            "FIELD_ENCRYPTION_KEY is not a valid Fernet key"
        ) from None


def encrypt(plaintext: str) -> str:
    """Return ``plaintext`` as a Fernet token."""
    return _fernet().encrypt(plaintext.encode()).decode()


def decrypt(token: str) -> str:
    """Return the text inside ``token``.

    Raises:
        SecretDecryptionError: If the token was made with a different key or is
            not a token at all.
    """
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken:
        raise SecretDecryptionError("Stored secret cannot be decrypted") from None


def mask(secret: str) -> str:
    """Return a display form of ``secret`` that never reveals all of it.

    Only long secrets show their last characters, so a short one leaks nothing.
    """
    if not secret:
        return ""
    if len(secret) >= _MIN_LENGTH_TO_REVEAL_TAIL:
        return f"{MASK_PREFIX}{secret[-_VISIBLE_TAIL:]}"
    return MASK_PREFIX
