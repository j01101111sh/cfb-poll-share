"""Settings for local development (``manage.py`` uses these by default)."""

from config.settings.base import *  # noqa: F403  # settings modules extend base
from config.settings.base import ALLOWED_HOSTS

DEBUG = True

# Always serve the usual local names, plus anything set in ALLOWED_HOSTS.
ALLOWED_HOSTS = [*ALLOWED_HOSTS, "localhost", "127.0.0.1", "[::1]"]
