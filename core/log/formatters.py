"""Log formatters: plain text, or one JSON object per line for log collectors.

Both write timestamps as ISO 8601 with a UTC offset, in the site time zone.
"""

import json
import logging
from datetime import datetime
from typing import Any, override
from zoneinfo import ZoneInfo

from core.log.context import NO_REQUEST_ID
from core.log.filters import record_extras

# ``extra=`` values of these types are copied into the JSON object as they are.
_JSON_SCALARS = (str, int, float, bool, type(None))


class TextFormatter(logging.Formatter):
    """The plain-text format, with ``asctime`` in the site time zone."""

    def __init__(
        self,
        fmt: str | None = None,
        *,
        time_zone: str = "UTC",
        **kwargs: Any,  # noqa: ANN401  # passed through to logging.Formatter
    ) -> None:
        """Format with ``fmt`` and stamp records in ``time_zone``."""
        super().__init__(fmt, **kwargs)
        self.time_zone = ZoneInfo(time_zone)

    @override
    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:
        """Return the record's time, such as ``2026-09-05 18:00:00.000-05:00``."""
        moment = datetime.fromtimestamp(record.created, tz=self.time_zone)
        if bool(datefmt):
            return moment.strftime(datefmt)
        return moment.isoformat(sep=" ", timespec="milliseconds")


class JsonFormatter(logging.Formatter):
    """Format each record as a single-line JSON object.

    Keys: ``timestamp`` (ISO 8601 with offset), ``level``, ``logger``, ``request_id``,
    ``message``, then ``exception`` and ``stack`` when present, then any scalar
    ``extra=`` values. Other extras, such as Django's ``request`` object, are
    left out because they do not serialise and may hold secrets.
    """

    def __init__(self, *, time_zone: str = "UTC") -> None:
        """Stamp records in ``time_zone``."""
        super().__init__()
        self.time_zone = ZoneInfo(time_zone)

    @override
    def format(self, record: logging.LogRecord) -> str:
        """Return ``record`` as a JSON string."""
        payload: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(
                record.created, self.time_zone
            ).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "request_id": getattr(record, "request_id", NO_REQUEST_ID),
            "message": record.getMessage(),
        }
        if bool(record.exc_info) and not bool(record.exc_text):
            record.exc_text = self.formatException(record.exc_info)
        if bool(record.exc_text):
            payload["exception"] = record.exc_text
        if bool(record.stack_info):
            payload["stack"] = self.formatStack(record.stack_info)
        for key, value in record_extras(record).items():
            if isinstance(value, _JSON_SCALARS) and key not in payload:
                payload[key] = value
        return json.dumps(payload, ensure_ascii=False)
