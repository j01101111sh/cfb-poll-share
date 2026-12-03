"""Who may sign up, decided by the ``REGISTRATION_MODE`` runtime setting.

The host picks the mode in the environment or the admin (see
``config.runtime_settings``). Views ask this module instead of comparing
strings, so the rules live in one place.
"""

import logging
from enum import StrEnum

from core.services import runtime_settings

logger = logging.getLogger(__name__)

SETTING_KEY = "REGISTRATION_MODE"


class RegistrationMode(StrEnum):
    """The values ``REGISTRATION_MODE`` accepts."""

    INVITE_ONLY = "invite_only"
    OPEN = "open"
    DISABLED = "disabled"


def registration_mode() -> RegistrationMode:
    """Return the mode in force now.

    A value that is not a mode cannot get here, because the environment is
    checked at startup and saved rows are validated. If a hand-edited row
    slips through, fall back to the safest mode that still works.
    """
    raw = runtime_settings.get_str(SETTING_KEY)
    try:
        return RegistrationMode(raw)
    except ValueError:
        logger.error("Unknown REGISTRATION_MODE %r; treating it as disabled", raw)
        return RegistrationMode.DISABLED


def public_signup_allowed(mode: RegistrationMode | None = None) -> bool:
    """Whether anyone may create an account without an invite."""
    return (mode or registration_mode()) is RegistrationMode.OPEN


def invite_redemption_allowed(mode: RegistrationMode | None = None) -> bool:
    """Whether an invite link may be used to create an account."""
    return (mode or registration_mode()) is not RegistrationMode.DISABLED
