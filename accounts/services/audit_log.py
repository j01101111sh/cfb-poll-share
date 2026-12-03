"""Log sign-ins and sign-outs, never passwords, tokens or typed usernames."""

import logging

from django.contrib.auth.signals import user_logged_in, user_logged_out
from django.http import HttpRequest

from accounts.models import User
from accounts.services.client_ip import client_ip

logger = logging.getLogger(__name__)


def log_login(
    sender: object, request: HttpRequest | None, user: User, **kwargs: object
) -> None:
    """Log a successful sign-in, from any entry point including the admin."""
    logger.info(
        "Sign-in succeeded: user_id=%s ip=%s",
        user.pk,
        client_ip(request) if request else "-",
    )


def log_logout(
    sender: object, request: HttpRequest | None, user: User | None, **kwargs: object
) -> None:
    """Log a sign-out. ``user`` is ``None`` when the session had expired."""
    logger.info(
        "Sign-out: user_id=%s ip=%s",
        user.pk if user else "-",
        client_ip(request) if request else "-",
    )


def connect_audit_signals() -> None:
    """Attach the receivers once, from ``AccountsConfig.ready``."""
    user_logged_in.connect(log_login, dispatch_uid="accounts.log_login")
    user_logged_out.connect(log_logout, dispatch_uid="accounts.log_logout")
