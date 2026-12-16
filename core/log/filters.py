"""Logging filters attached to the console handler and loggers in ``LOGGING``."""

import logging
from collections.abc import Iterable, Mapping
from typing import override

from django.http import HttpRequest

from config.env import env
from core.health_paths import HEALTH_CHECK_PATHS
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


class HealthCheckAccessFilter(logging.Filter):
    """Drop access-log lines for health probes that succeeded.

    Compose and Docker probe ``/healthz`` and ``/readyz`` every few seconds, so
    logging each success at INFO would bury real traffic. Failed probes (status
    400 and up) are kept. Attach it to the ``django.server`` logger, whose
    records carry the request line as their first argument.
    """

    @override
    def filter(self, record: logging.LogRecord) -> bool:
        """Return False for a successful health probe, True for anything else."""
        status_code = getattr(record, "status_code", None)
        if not isinstance(status_code, int) or status_code >= 400:
            return True
        if not isinstance(record.args, tuple) or not record.args:
            return True
        request_line = record.args[0]
        if not isinstance(request_line, str):
            return True
        # "GET /readyz?verbose=1 HTTP/1.1" -> "/readyz"
        parts = request_line.split()
        if len(parts) < 2:
            return True
        path = parts[1].split("?", 1)[0]
        return path not in HEALTH_CHECK_PATHS


class GunicornHealthCheckAccessFilter(logging.Filter):
    """Drop Gunicorn access lines for health probes that succeeded.

    Gunicorn passes its request fields as one mapping of atoms: ``U`` is the
    URL path and ``s`` the status code (both strings).
    """

    @override
    def filter(self, record: logging.LogRecord) -> bool:
        """Return False for a successful health probe, True for anything else."""
        atoms = record.args
        if not isinstance(atoms, Mapping):
            return True
        try:
            status_code = int(str(atoms["s"]))
        except KeyError, ValueError:
            return True
        return status_code >= 400 or str(atoms.get("U", "")) not in HEALTH_CHECK_PATHS
