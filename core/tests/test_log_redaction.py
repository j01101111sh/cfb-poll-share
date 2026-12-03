"""Tests for ``core.log.redaction``."""

import secrets

import pytest

from core.log.redaction import (
    REDACTED,
    is_secret_name,
    redact,
    register_secret,
    register_secrets,
)


def test_registered_value_is_masked_anywhere() -> None:
    """A registered value is masked wherever it appears in the text."""
    key = secrets.token_urlsafe(24)
    register_secret(key)
    assert redact(f"calling CFBD with {key}!") == f"calling CFBD with {REDACTED}!"


def test_short_values_are_not_registered() -> None:
    """Values under eight characters are ignored, so ordinary words survive."""
    register_secret("team")
    assert redact("team stats") == "team stats"


def test_longer_secret_is_masked_whole() -> None:
    """A secret that contains another registered secret is masked as one piece."""
    inner = secrets.token_hex(8)
    outer = f"{inner}{secrets.token_hex(8)}"
    register_secrets([inner, outer])
    assert redact(outer) == REDACTED


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("GET /invite/AbC-12_xyz/ 200", f"GET /invite/{REDACTED}/ 200"),
        ("GET /invite/AbC-12_xyz", f"GET /invite/{REDACTED}"),
        ("POST /setup/s3tup-T0ken?next=/ 302", f"POST /setup/{REDACTED}?next=/ 302"),
        ("GET /setup/ 200", "GET /setup/ 200"),
        ("Authorization: Bearer abc.DEF-123", f"Authorization: Bearer {REDACTED}"),
        (
            "postgres://user:hunter2@db:5432/cfb",
            f"postgres://user:{REDACTED}@db:5432/cfb",
        ),
        ("token=abc123&page=2", f"token={REDACTED}&page=2"),
        ("setup token: abc123", f"setup token: {REDACTED}"),
        ("invite_token=abc123", f"invite_token={REDACTED}"),
        ("{'password': 'hunter2'}", f"{{'password': '{REDACTED}'}}"),
        ('{"api_key": "abc123"}', f'{{"api_key": "{REDACTED}"}}'),
        ("X-Api-Key: abc123", f"X-Api-Key: {REDACTED}"),
        ("csrfmiddlewaretoken=abc123", f"csrfmiddlewaretoken={REDACTED}"),
        ("synced 130 teams for 2026", "synced 130 teams for 2026"),
    ],
)
def test_secret_shaped_text_is_masked(text: str, expected: str) -> None:
    """Tokens, keys and passwords are masked by where they appear; prose is not."""
    assert redact(text) == expected


def test_redaction_is_idempotent() -> None:
    """Masking already-masked text changes nothing."""
    once = redact("GET /invite/abc123/?token=def456 Bearer ghi789")
    assert redact(once) == once


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("invite_token", True),
        ("setup-token", True),
        ("CFBD_API_KEY", True),
        ("password", True),
        ("client_secret", True),
        ("season", False),
        ("path", False),
        ("primary_key", False),
    ],
)
def test_is_secret_name(name: str, expected: bool) -> None:
    """Names that mention tokens, secrets, passwords or API keys are secret."""
    assert is_secret_name(name) is expected
