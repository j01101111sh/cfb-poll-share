"""Rate limit on public signup, per client IP (E4-09)."""

import logging

from django.http import HttpRequest

from accounts.services.client_ip import client_ip
from accounts.services.rate_limit import FailureLimit
from core.services import runtime_settings

logger = logging.getLogger(__name__)

MAX_SETTING = "SIGNUP_MAX_PER_IP"
WINDOW_SETTING = "SIGNUP_WINDOW_MINUTES"

TOO_MANY_SIGNUPS = (
    "Too many accounts were created from your network recently. "
    "Wait a while and try again, or ask the host for an invite."
)


def _limit() -> FailureLimit:
    """Return the per-IP limit from the runtime settings.

    Read on every call so an admin change applies on the next request.
    """
    return FailureLimit(
        scope="signup-ip",
        max_failures=runtime_settings.get_int(MAX_SETTING),
        window_seconds=runtime_settings.get_int(WINDOW_SETTING) * 60,
    )


def is_signup_blocked(request: HttpRequest) -> bool:
    """Return whether this client has used up its signups in the window.

    Only accounts actually created count, so a typo in the form never locks
    anyone out. Invite redemption is not throttled; see docs/accounts.md.
    """
    ip = client_ip(request)
    blocked = _limit().is_blocked(ip)
    if blocked:
        # Never log form data: it holds the password.
        logger.warning("Signup refused, rate limit reached: ip=%s", ip)
    return blocked


def record_signup(request: HttpRequest) -> None:
    """Count one created account against the client's address."""
    ip = client_ip(request)
    total = _limit().record(ip)
    logger.info("Signup counted: ip=%s signups_in_window=%d", ip, total)
