"""Settings for local development (``manage.py`` uses these by default)."""

from config.base_url import dev_trusted_origins
from config.settings.base import *  # noqa: F403  # settings modules extend base
from config.settings.base import (
    ALLOWED_HOSTS,
    APP_BASE_URL,
    CSRF_TRUSTED_ORIGINS,
    DATA_DIR,
)

DEBUG = True

# Always serve the usual local names, plus the hosts APP_BASE_URL derives.
ALLOWED_HOSTS = list(dict.fromkeys([*ALLOWED_HOSTS, "localhost", "127.0.0.1", "[::1]"]))

# Port forwarding (Codespaces, dev containers, tunnels) can present the request as
# localhost over either scheme, so trust those origins too. Dev only: prod keeps
# exactly the origins APP_BASE_URL derives.
CSRF_TRUSTED_ORIGINS = dev_trusted_origins(CSRF_TRUSTED_ORIGINS, APP_BASE_URL)

# Backfill, export and seed commands also write their log to a file per run here
# (see docs/logging.md). Unset in base and prod, which log to the console only.
COMMAND_LOG_DIR = DATA_DIR / "logs"
