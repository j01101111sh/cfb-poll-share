"""Settings for local development (``manage.py`` uses these by default)."""

from config.base_url import dev_trusted_origins
from config.log_config import build_logging_config
from config.settings.base import *  # noqa: F403  # settings modules extend base
from config.settings.base import (
    ALLOWED_HOSTS,
    APP_BASE_URL,
    CSRF_TRUSTED_ORIGINS,
    DATA_DIR,
    GUNICORN_ACCESS_LOG,
    LOG_FORMAT,
    LOG_LEVEL,
    LOG_LEVEL_OVERRIDES,
    LOG_SQL_REQUESTED,
    LOG_TIME_ZONE,
)

DEBUG = True

# Always serve the usual local names, plus the hosts APP_BASE_URL derives.
# ``.github.dev`` covers every Codespaces forwarded address (``*.app.github.dev``).
ALLOWED_HOSTS = list(
    dict.fromkeys([*ALLOWED_HOSTS, "localhost", "127.0.0.1", "[::1]", ".github.dev"])
)

# Port forwarding (Codespaces, dev containers, tunnels) can present the request as
# localhost over either scheme, so trust those origins too. Dev only: prod keeps
# exactly the origins APP_BASE_URL derives.
CSRF_TRUSTED_ORIGINS = [
    *dev_trusted_origins(CSRF_TRUSTED_ORIGINS, APP_BASE_URL),
    "https://*.github.dev",
]

# Backfill, export and seed commands also write their log to a file per run here
# (see docs/logging.md). Unset in base and prod, which log to the console only.
COMMAND_LOG_DIR = DATA_DIR / "logs"

# LOG_SQL logs every query at DEBUG. An explicit LOG_LEVELS entry for the same
# logger wins. The queries go through the console handler's redaction filters.
LOG_SQL = LOG_SQL_REQUESTED
if LOG_SQL:
    LOGGING = build_logging_config(
        level=LOG_LEVEL,
        json_output=LOG_FORMAT == "json",
        logger_levels={"django.db.backends": "DEBUG", **LOG_LEVEL_OVERRIDES},
        gunicorn_access=GUNICORN_ACCESS_LOG,
        time_zone=LOG_TIME_ZONE,
    )
