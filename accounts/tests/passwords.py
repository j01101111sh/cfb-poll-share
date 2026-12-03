"""Throwaway passwords for tests, generated so no secret is hardcoded."""

import secrets


def new_password() -> str:
    """Return a long random password that passes the configured validators."""
    return secrets.token_urlsafe(24)
