"""Rate limits on failed sign-ins, per client IP and per username."""

import logging

from django.conf import settings

from accounts.services.rate_limit import FailureLimit

logger = logging.getLogger(__name__)


def _ip_limit() -> FailureLimit:
    """Return the per-IP limit from settings."""
    return FailureLimit(
        scope="login-ip",
        max_failures=settings.LOGIN_MAX_FAILURES_PER_IP,
        window_seconds=settings.LOGIN_FAILURE_WINDOW_SECONDS,
    )


def _username_limit() -> FailureLimit:
    """Return the per-username limit from settings."""
    return FailureLimit(
        scope="login-user",
        max_failures=settings.LOGIN_MAX_FAILURES_PER_USERNAME,
        window_seconds=settings.LOGIN_FAILURE_WINDOW_SECONDS,
    )


def normalize_username(username: str) -> str:
    """Return the form of ``username`` that counters are keyed on."""
    return username.strip().casefold()


def is_login_blocked(*, ip: str, username: str) -> bool:
    """Return whether this attempt must be refused before checking the password.

    Counters key on what was typed, not on whether the account exists, so the
    answer never hints at which usernames are real.
    """
    ip_blocked = _ip_limit().is_blocked(ip)
    user_blocked = _username_limit().is_blocked(normalize_username(username))
    if ip_blocked or user_blocked:
        # Never the typed username: it may be a password pasted in the wrong box.
        logger.warning(
            "Sign-in refused while locked out: ip=%s ip_locked=%s username_locked=%s",
            ip,
            ip_blocked,
            user_blocked,
        )
    return ip_blocked or user_blocked


def record_login_failure(*, ip: str, username: str) -> None:
    """Count one failed sign-in against the IP and the username."""
    ip_total = _ip_limit().record(ip)
    user_total = _username_limit().record(normalize_username(username))
    logger.info(
        "Failed sign-in counted: ip=%s ip_failures=%d username_failures=%d",
        ip,
        ip_total,
        user_total,
    )
    # A lockout starts on the failure that reaches the limit, so log it once.
    if ip_total == settings.LOGIN_MAX_FAILURES_PER_IP:
        logger.warning("Sign-in lockout started: scope=ip ip=%s", ip)
    if user_total == settings.LOGIN_MAX_FAILURES_PER_USERNAME:
        logger.warning(
            "Sign-in lockout started: scope=username ip=%s username_failures=%d",
            ip,
            user_total,
        )


def record_login_success(*, username: str) -> None:
    """Clear the username's failures after a success.

    The IP's failures stay, so one good account on a shared address cannot
    wipe out a guessing run from it.
    """
    _username_limit().clear(normalize_username(username))
