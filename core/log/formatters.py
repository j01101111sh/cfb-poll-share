"""Log formatters: one JSON object per line, for production log collectors."""

import json
import logging
from datetime import UTC, datetime
from typing import override

from core.log.context import NO_REQUEST_ID
from core.log.filters import record_extras

# ``extra=`` values of these types are copied into the JSON object as they are.
_JSON_SCALARS = (str, int, float, bool, type(None))


class JsonFormatter(logging.Formatter):
    """Format each record as a single-line JSON object.

    Keys: ``timestamp`` (ISO 8601, UTC), ``level``, ``logger``, ``request_id``,
    ``message``, then ``exception`` and ``stack`` when present, then any scalar
    ``extra=`` values. Other extras, such as Django's ``request`` object, are
    left out because they do not serialise and may hold secrets.
    """

    @override
    def format(self, record: logging.LogRecord) -> str:
        """Return ``record`` as a JSON string."""
        payload: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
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
