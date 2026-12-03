"""Logging filters attached to the console handler in ``LOGGING``."""

import logging
from collections.abc import Iterable
from typing import override

from django.http import HttpRequest

from config.env import env
from core.log.context import NO_REQUEST_ID, REQUEST_ID_META_KEY, get_request_id
from core.log.redaction import REDACTED, is_secret_name, redact, register_secrets

# Attributes every LogRecord has. Anything else came from ``extra=``.
_STANDARD_ATTRS: frozenset[str] = frozenset(
    logging.LogRecord("", 0, "", 0, "", None, None).__dict__
) | {"message", "asctime", "request_id"}


def record_extras(record: logging.LogRecord) -> dict[str, object]:
    """Return the attributes added to ``record`` through ``extra=``."""
    return {
        key: value
        for key, value in record.__dict__.items()
        if key not in _STANDARD_ATTRS and not key.startswith("_")
    }


class RequestIdFilter(logging.Filter):
    """Add ``request_id`` to every record, so formatters can always show it."""

    @override
    def filter(self, record: logging.LogRecord) -> bool:
        """Set ``record.request_id`` and keep the record.

        The id comes from the current context or, failing that, from the
        ``request`` that Django attaches to its own request log records.
        """
        request_id = get_request_id()
        request = getattr(record, "request", None)
        if request_id == NO_REQUEST_ID and isinstance(request, HttpRequest):
            request_id = str(request.META.get(REQUEST_ID_META_KEY, NO_REQUEST_ID))
        record.request_id = request_id
        return True


class SecretRedactionFilter(logging.Filter):
    """Mask secrets in a record's message, traceback, stack and string extras.

    The message is rendered (``msg % args``) before masking, so a secret passed
    as an argument is caught too. The record is changed in place and always kept.
    """

    def __init__(self, values: Iterable[str] | None = None) -> None:
        """Register the values to mask.

        Args:
            values: The secret values to mask. When ``None``, the values of every
                variable that ``config.env`` registered as secret are used.
        """
        super().__init__()
        register_secrets(env.secret_values() if values is None else values)

    @override
    def filter(self, record: logging.LogRecord) -> bool:
        """Replace the record's text fields with redacted copies."""
        try:
            message = record.getMessage()
        except Exception:
            # A bad format string must not crash the code that logged it.
            message = f"{record.msg} {record.args!r}"
        record.msg = redact(message)
        record.args = None
        if bool(record.exc_info) and not bool(record.exc_text):
            # Format the traceback now so the formatter reuses the masked text.
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        if bool(record.exc_text):
            record.exc_text = redact(record.exc_text)
        if bool(record.stack_info):
            record.stack_info = redact(record.stack_info)
        for key, value in record_extras(record).items():
            if is_secret_name(key):
                # extra={"invite_token": ...}: the name says it all.
                setattr(record, key, REDACTED)
            elif isinstance(value, str):
                setattr(record, key, redact(value))
        return True
