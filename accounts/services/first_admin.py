"""Create the first admin, from the environment or from the setup screen."""

import logging
from dataclasses import dataclass

from django.contrib.auth.password_validation import validate_password
from django.db import transaction

from accounts.models import SetupToken, User
from accounts.services import setup_token

logger = logging.getLogger(__name__)

# Once an admin has been seen, one never "un-exists" in a way the redirect needs
# to react to, so remember it and spare every request a query. Per process.
_admin_seen = False


class SetupClosedError(Exception):
    """An admin already exists, so the setup screen is gone."""


class InvalidSetupTokenError(Exception):
    """The submitted token does not match the one printed in the log."""


@dataclass(frozen=True, slots=True, kw_only=True)
class EnvCredentials:
    """The admin account named by ``ADMIN_USERNAME`` and ``ADMIN_PASSWORD``."""

    username: str
    password: str


def forget_admin_seen() -> None:
    """Drop the in-process memory that an admin exists (used by tests)."""
    global _admin_seen
    _admin_seen = False


def admin_exists() -> bool:
    """Return whether an active superuser exists."""
    return User.objects.filter(is_superuser=True, is_active=True).exists()


def setup_required() -> bool:
    """Return whether the site still has no admin and must show ``/setup/``."""
    global _admin_seen
    if _admin_seen:
        return False
    if admin_exists():
        _admin_seen = True
        return False
    return True


def create_admin_from_env(credentials: EnvCredentials) -> bool:
    """Create the superuser named in the environment, once.

    Does nothing, and returns ``False``, when an admin already exists or the
    username is taken, so a later start never touches an existing password.

    Raises:
        ValidationError: If the password fails the configured validators.
    """
    if admin_exists():
        return False
    if User.objects.filter(username=credentials.username).exists():
        logger.warning(
            "ADMIN_USERNAME names an account that is not an admin; "
            "leaving it alone and using the setup screen instead"
        )
        return False
    validate_password(credentials.password)
    User.objects.create_superuser(
        username=credentials.username,
        email=None,
        password=credentials.password,
    )
    logger.info("Created the first admin from ADMIN_USERNAME and ADMIN_PASSWORD")
    return True


def claim_first_admin(*, token: str, username: str, password: str) -> User:
    """Create the first admin if ``token`` is the printed setup token.

    The token row is locked for the duration, so two visitors submitting the
    right token at once cannot both create an admin: the second finds the first
    one's admin (and no token) and is refused.

    Raises:
        SetupClosedError: If an admin already exists.
        InvalidSetupTokenError: If the token is wrong or none was issued.
        ValidationError: If the password fails the configured validators.
    """
    global _admin_seen
    with transaction.atomic():
        stored = SetupToken.objects.select_for_update().first()
        if admin_exists():
            raise SetupClosedError
        if stored is None or not setup_token.matches(stored.token, token):
            raise InvalidSetupTokenError
        validate_password(password)
        user = User.objects.create_superuser(
            username=username, email=None, password=password
        )
        SetupToken.objects.all().delete()
    setup_token.remove_token_file()
    _admin_seen = True
    logger.info("Created the first admin through the setup screen: user_id=%s", user.pk)
    return user
