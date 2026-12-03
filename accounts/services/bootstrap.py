"""Startup hook that makes sure the site gets a first admin."""

import logging

from django.conf import settings

from accounts.services import first_admin, setup_token

logger = logging.getLogger(__name__)


def bootstrap_admin() -> None:
    """Create the admin from the environment, or print a setup token.

    Runs on every container start under the startup lock, and is idempotent:

    - an admin exists: drop any leftover token and stop;
    - ``ADMIN_USERNAME`` and ``ADMIN_PASSWORD`` are both set: create the admin;
    - otherwise: make (or reuse) a setup token and print it to stderr.
    """
    if first_admin.admin_exists():
        setup_token.discard_tokens()
        return

    username = str(settings.ADMIN_USERNAME)
    password = str(settings.ADMIN_PASSWORD)
    if bool(username) != bool(password):
        logger.warning(
            "Set both ADMIN_USERNAME and ADMIN_PASSWORD or neither; ignoring the one set"
        )
    elif username and first_admin.create_admin_from_env(
        first_admin.EnvCredentials(username=username, password=password)
    ):
        setup_token.discard_tokens()
        return

    setup_token.announce(setup_token.ensure_token())
