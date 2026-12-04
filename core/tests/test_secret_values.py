"""Tests for encrypting and masking secret values."""

import pytest
from cryptography.fernet import Fernet
from django.core.exceptions import ImproperlyConfigured
from pytest_django.fixtures import Settings

from core.services import secret_values


def test_round_trip_does_not_store_plaintext() -> None:
    """Encrypting hides the value and decrypting restores it."""
    token = secret_values.encrypt("my-secret-key")
    assert "my-secret-key" not in token
    assert secret_values.decrypt(token) == "my-secret-key"


def test_other_key_cannot_decrypt(settings: Settings) -> None:
    """A token made with a different key is reported, not returned."""
    token = secret_values.encrypt("my-secret-key")
    settings.FIELD_ENCRYPTION_KEY = Fernet.generate_key().decode()
    with pytest.raises(secret_values.SecretDecryptionError):
        secret_values.decrypt(token)


def test_garbage_is_not_decrypted() -> None:
    """Text that is not a token raises the same error."""
    with pytest.raises(secret_values.SecretDecryptionError):
        secret_values.decrypt("plain text")


@pytest.mark.parametrize("key", ["", "not-a-fernet-key"])
def test_missing_or_invalid_key_is_a_configuration_error(
    settings: Settings, key: str
) -> None:
    """Without a usable FIELD_ENCRYPTION_KEY nothing is encrypted."""
    settings.FIELD_ENCRYPTION_KEY = key
    with pytest.raises(ImproperlyConfigured):
        secret_values.encrypt("x")


@pytest.mark.parametrize(
    ("secret", "masked"),
    [
        ("", ""),
        ("short", secret_values.MASK_PREFIX),
        ("abcdefghijklmnop1234", f"{secret_values.MASK_PREFIX}1234"),
    ],
)
def test_mask_reveals_at_most_the_tail_of_long_secrets(
    secret: str, masked: str
) -> None:
    """Short secrets leak nothing; long ones show their last four characters."""
    assert secret_values.mask(secret) == masked
