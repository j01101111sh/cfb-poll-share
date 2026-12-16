"""The ``LOGGING`` dictConfig shared by every settings module.

Everything goes to one console handler (stderr), which containers and Compose
collect. That handler stamps each record with the request id and masks secrets
before any formatter sees it, so no logger can bypass either step.
"""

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


def build_logging_config(*, level: str, json_output: bool) -> dict[str, Any]:
    """Return a ``LOGGING`` dictConfig.

    Args:
        level: The level for the root and ``django`` loggers.
        json_output: Write one JSON object per line instead of plain text.
    """
    return {
        "version": 1,
        "disable_existing_loggers": False,
        "filters": {
            "request_id": {"()": "core.log.filters.RequestIdFilter"},
            "redact_secrets": {"()": "core.log.filters.SecretRedactionFilter"},
            "skip_health_checks": {"()": "core.log.filters.HealthCheckAccessFilter"},
        },
        "formatters": {
            "text": {"format": TEXT_FORMAT},
            "json": {"()": "core.log.formatters.JsonFormatter"},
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
            "django.server": {
                "handlers": ["console"],
                "filters": ["skip_health_checks"],
                "level": "INFO",
                "propagate": False,
            },
        },
    }
