"""Accounts a test needs, created through the stack when the journey did not."""

import logging
from pathlib import Path

import httpx

from e2e.support.config import CONFIG
from e2e.support.stack import DEV_SETTINGS, run_in_stack, run_shell

logger = logging.getLogger(__name__)

CREATE_USER_SCRIPT = Path(__file__).with_name("create_user_script.py")
FRIEND_PASSWORD = "friend-only-Hk4-passphrase"  # nosec B105  # throwaway test account


def setup_is_open() -> bool:
    """Return True while the stack has no admin (``/setup/`` answers 200)."""
    return (
        httpx.get(f"{CONFIG.base_url}/setup/", follow_redirects=False).status_code
        == 200
    )


def _create_user(username: str, password: str, display_name: str, role: str) -> None:
    """Run the create-user script in the stack."""
    run_in_stack(
        "env",
        DEV_SETTINGS,
        f"E2E_USERNAME={username}",
        f"E2E_PASSWORD={password}",
        f"E2E_DISPLAY_NAME={display_name}",
        f"E2E_ROLE={role}",
        "python",
        "manage.py",
        "shell",
        "-c",
        CREATE_USER_SCRIPT.read_text(encoding="utf-8"),
    )


def ensure_admin() -> None:
    """Make sure the stack has an admin, creating the usual one if it has none.

    The first-run test claims the admin through ``/setup/`` and so never calls
    this. Every other module does, so it can run alone against a fresh stack.
    """
    if setup_is_open():
        logger.info("No admin yet; creating %s directly", CONFIG.admin_username)
        _create_user(CONFIG.admin_username, CONFIG.admin_password, "", "admin")


def create_member(username: str, display_name: str) -> str:
    """Create a member account and return its password."""
    _create_user(username, FRIEND_PASSWORD, display_name, "member")
    return FRIEND_PASSWORD


AGE_ACCOUNT_CODE = """
import os
from datetime import timedelta

from django.utils import timezone

from accounts.models import User

User.objects.filter(username=os.environ["E2E_USERNAME"]).update(
    date_joined=timezone.now() - timedelta(days=2)
)
"""


def age_account(username: str) -> None:
    """Make ``username`` two days old, so a new-account posting limit does not apply.

    The forum refuses posts from accounts younger than
    ``FORUM_MIN_ACCOUNT_AGE_MINUTES``, and a test account is seconds old.
    """
    run_shell(AGE_ACCOUNT_CODE, E2E_USERNAME=username)
