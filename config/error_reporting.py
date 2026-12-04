"""Opt-in error reporting to Sentry (E12-06).

Nothing is sent unless the host sets ``SENTRY_DSN``. When it is set, events are
scrubbed before they leave the process: request data, cookies, headers, user
details and local variables are dropped, and every remaining string passes
through the log redaction filter so the CFBD key, tokens and passwords are
masked.
"""

import logging
from typing import cast

import sentry_sdk
from sentry_sdk.types import Breadcrumb, Event, Hint
from sentry_sdk.utils import BadDsn

from core.log.redaction import redact

logger = logging.getLogger(__name__)

# Event keys that can carry personal data and are never sent.
_DROPPED_EVENT_KEYS: tuple[str, ...] = ("user", "server_name", "request")


def scrub[T](value: T) -> T:
    """Return ``value`` with every string redacted, recursing into containers."""
    # Containers keep their shape, so the cast back to T is safe.
    result: object = value
    if isinstance(value, str):
        result = redact(value)
    elif isinstance(value, dict):
        result = {key: scrub(item) for key, item in value.items()}
    elif isinstance(value, list):
        result = [scrub(item) for item in value]
    elif isinstance(value, tuple):
        result = tuple(scrub(item) for item in value)
    return cast("T", result)


def scrub_event(event: Event, hint: Hint) -> Event | None:
    """Sentry ``before_send`` hook: drop personal data and redact secrets.

    Only the exception, its stack and the log message survive. The request
    (URL, query string, headers, cookies, body), the user and the host name are
    removed, because they can hold personal data and invite or setup tokens.
    """
    for key in _DROPPED_EVENT_KEYS:
        event.pop(key, None)  # ty: ignore[no-matching-overload]  # dynamic key on a TypedDict
    return scrub(event)


def scrub_breadcrumb(crumb: Breadcrumb, hint: Hint) -> Breadcrumb | None:
    """Sentry ``before_breadcrumb`` hook: redact secrets from a breadcrumb."""
    return scrub(crumb)


def init_error_reporting(dsn: str, *, release: str, environment: str) -> bool:
    """Start Sentry when ``dsn`` is set, and return whether it started."""
    if not dsn:
        return False
    try:
        _start(dsn, release=release, environment=environment)
    except BadDsn:
        # A typo in an optional feature must not stop the app from starting.
        logger.warning("SENTRY_DSN is not a valid DSN; error reporting is off")
        return False
    logger.info("Error reporting is on (SENTRY_DSN is set)")
    return True


def _start(dsn: str, *, release: str, environment: str) -> None:
    """Initialise the Sentry SDK with the most private options."""
    sentry_sdk.init(
        dsn=dsn,
        release=release,
        environment=environment,
        # Collect as little as possible. Locals can hold the CFBD key or a
        # password, and requests carry cookies, tokens and personal data.
        data_collection={
            "user_info": False,
            "cookies": {"mode": "off"},
            "http_headers": {"request": {"mode": "off"}},
            "http_bodies": [],
            "url_query_params": {"mode": "off"},
            "database_query_data": False,
            "queues": False,
            "stack_frame_variables": False,
        },
        max_request_body_size="never",
        # Errors only: no performance traces and no profiling.
        traces_sample_rate=0.0,
        before_send=scrub_event,
        before_breadcrumb=scrub_breadcrumb,
    )
