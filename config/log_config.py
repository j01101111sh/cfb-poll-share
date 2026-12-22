"""The ``LOGGING`` dictConfig shared by every settings module.

Everything goes to one console handler (stderr), which containers and Compose
collect. That handler stamps each record with the request id and masks secrets
before any formatter sees it, so no logger can bypass either step.
"""

import re
from typing import Any

from django.core.exceptions import ImproperlyConfigured

LOG_LEVELS: tuple[str, ...] = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")

TEXT_FORMAT = "%(asctime)s %(levelname)s [%(request_id)s] %(name)s: %(message)s"


def parse_log_level(raw: str) -> str:
    """Return ``raw`` as an upper-case standard level name.

    Raises:
        ImproperlyConfigured: If ``raw`` is not one of ``LOG_LEVELS``.
    """
    level = raw.strip().upper()
    if level not in LOG_LEVELS:
        allowed = ", ".join(LOG_LEVELS)
        raise ImproperlyConfigured(f"LOG_LEVEL must be one of {allowed}, not {raw!r}")
    return level


_LOGGER_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*")


def parse_logger_levels(raw: str) -> dict[str, str]:
    """Return ``{logger name: level}`` from ``stats.sync=DEBUG,django=WARNING``.

    Blank entries are skipped, so an empty value gives no overrides.

    Raises:
        ImproperlyConfigured: If an entry is not ``name=LEVEL`` with a valid
            dotted logger name and a standard level.
    """
    levels: dict[str, str] = {}
    for entry in raw.split(","):
        if not entry.strip():
            continue
        name, separator, level = (part.strip() for part in entry.partition("="))
        if not separator or not _LOGGER_NAME.fullmatch(name):
            raise ImproperlyConfigured(
                f"LOG_LEVELS entries must look like logger.name=LEVEL, not {entry!r}"
            )
        if level.upper() not in LOG_LEVELS:
            allowed = ", ".join(LOG_LEVELS)
            raise ImproperlyConfigured(
                f"LOG_LEVELS level for {name!r} must be one of {allowed}, not {level!r}"
            )
        levels[name] = level.upper()
    return levels


LOG_FORMATS: tuple[str, ...] = ("text", "json")


def parse_log_format(raw: str, *, default: str) -> str:
    """Return the log format named by ``raw``, or ``default`` when it is empty.

    Raises:
        ImproperlyConfigured: If ``raw`` is neither ``text`` nor ``json``.
    """
    value = raw.strip().lower()
    if not value:
        return default
    if value not in LOG_FORMATS:
        allowed = ", ".join(LOG_FORMATS)
        raise ImproperlyConfigured(f"LOG_FORMAT must be one of {allowed}, not {raw!r}")
    return value


def build_logging_config(
    *,
    level: str,
    json_output: bool,
    logger_levels: dict[str, str] | None = None,
    gunicorn_access: bool = False,
    time_zone: str = "UTC",
) -> dict[str, Any]:
    """Return a ``LOGGING`` dictConfig.

    Args:
        level: The level for the root and ``django`` loggers.
        json_output: Write one JSON object per line instead of plain text.
        logger_levels: Per-logger levels applied on top of ``level``.
        gunicorn_access: Log Gunicorn's access lines (health probes excepted).
        time_zone: IANA zone the timestamps are written in, with its offset.
    """
    config: dict[str, Any] = {
        "version": 1,
        "disable_existing_loggers": False,
        "filters": {
            "request_id": {"()": "core.log.filters.RequestIdFilter"},
            "redact_secrets": {"()": "core.log.filters.SecretRedactionFilter"},
            "skip_health_checks": {"()": "core.log.filters.HealthCheckAccessFilter"},
            "skip_gunicorn_health_checks": {
                "()": "core.log.filters.GunicornHealthCheckAccessFilter"
            },
        },
        "formatters": {
            "text": {
                "()": "core.log.formatters.TextFormatter",
                "fmt": TEXT_FORMAT,
                "time_zone": time_zone,
            },
            "json": {
                "()": "core.log.formatters.JsonFormatter",
                "time_zone": time_zone,
            },
        },
        "handlers": {
            "console": {
                "class": "logging.StreamHandler",
                # Order matters: the id is added, then every text field is masked.
                "filters": ["request_id", "redact_secrets"],
                "formatter": "json" if json_output else "text",
            },
        },
        "root": {"handlers": ["console"], "level": level},
        "loggers": {
            # Replace Django's default handlers (including mail_admins), so its
            # records go through the same filters as everything else.
            "django": {"handlers": ["console"], "level": level, "propagate": False},
            # runserver's access log, which includes paths such as invite links.
            # Successful health probes are dropped (see HealthCheckAccessFilter).
            # Gunicorn's error log (boot, timeouts, killed workers). Without this it
            # keeps Gunicorn's own plain-text format and skips the filters.
            "gunicorn.error": {
                "handlers": ["console"],
                "level": level,
                "propagate": False,
            },
            # A logconfig_dict makes Gunicorn emit access lines, so the level is
            # raised above INFO to keep the access log off unless it is asked
            # for (GUNICORN_ACCESS_LOG). Request lines hold paths such as invite
            # links, which the console handler's redaction filter masks.
            "gunicorn.access": {
                "handlers": ["console"],
                "filters": ["skip_gunicorn_health_checks"],
                "level": "INFO" if gunicorn_access else "CRITICAL",
                "propagate": False,
            },
            "django.server": {
                "handlers": ["console"],
                "filters": ["skip_health_checks"],
                "level": "INFO",
                "propagate": False,
            },
        },
    }
    for name, logger_level in (logger_levels or {}).items():
        # A logger configured above keeps its handlers; others just get a level
        # and propagate to the root's console handler.
        config["loggers"].setdefault(name, {})["level"] = logger_level
    return config
