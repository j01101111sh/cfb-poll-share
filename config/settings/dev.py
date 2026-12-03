"""Settings for local development (``manage.py`` uses these by default)."""

from config.settings.base import *  # noqa: F403  # settings modules extend base
from config.settings.base import ALLOWED_HOSTS

DEBUG = True

# Always serve the usual local names, plus the hosts APP_BASE_URL derives.
ALLOWED_HOSTS = list(dict.fromkeys([*ALLOWED_HOSTS, "localhost", "127.0.0.1", "[::1]"]))
