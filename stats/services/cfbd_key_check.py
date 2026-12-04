"""Check the configured CFBD key with one call to ``/info``."""

import logging
from dataclasses import dataclass

from stats.services.cfbd_client import JSONValue, build_client

logger = logging.getLogger(__name__)

FREE_TIER = "Free"


@dataclass(frozen=True, slots=True)
class KeyCheck:
    """What CFBD says about the key: its tier and the calls it has left."""

    tier: str
    remaining_calls: int | None


def _tier_name(level: object) -> str:
    """Return the tier for CFBD's ``patronLevel`` (0 is the free tier)."""
    if isinstance(level, int) and not isinstance(level, bool) and level > 0:
        return f"Patreon tier {level}"
    return FREE_TIER


def parse_info(body: JSONValue) -> KeyCheck:
    """Read the tier and remaining calls from an ``/info`` response body."""
    if not isinstance(body, dict):
        return KeyCheck(tier=FREE_TIER, remaining_calls=None)
    remaining = body.get("remainingCalls")
    return KeyCheck(
        tier=_tier_name(body.get("patronLevel")),
        remaining_calls=remaining
        if isinstance(remaining, int) and not isinstance(remaining, bool)
        else None,
    )


def check_key() -> KeyCheck:
    """Call ``/info`` once with the effective key and report the result.

    This costs one call of the monthly quota and is never retried.

    Raises:
        CfbdNotConfiguredError: If no key is set.
        CfbdQuotaExhaustedError: If the quota is spent.
        CfbdRequestError: If CFBD refuses the key or cannot be reached.
    """
    with build_client(max_retries=0) as client:
        result = parse_info(client.get("/info"))
    logger.info("CFBD key check succeeded (%s tier)", result.tier)
    return result
