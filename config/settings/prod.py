"""Settings for production (the WSGI and ASGI entry points use these)."""

from config.env import env
from config.log_config import build_logging_config, parse_log_format
from config.settings.base import *  # noqa: F403  # settings modules extend base
from config.settings.base import (
    GUNICORN_ACCESS_LOG,
    LOG_FORMAT_OVERRIDE,
    LOG_LEVEL,
    LOG_LEVEL_OVERRIDES,
    LOG_TIME_ZONE,
)

DEBUG = False

# collectstatic writes content-hashed, gzipped copies of every static file, and
# WhiteNoise serves the hashed names with far-future, immutable cache headers.
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}

# The app sends no email yet, and the console backend is development-only
# (`check --deploy` rejects it). SMTP is Django's default, so say so here; the
# first feature that sends mail adds its connection settings (host, login).
MAILERS = {
    "default": {
        "BACKEND": "django.core.mail.backends.smtp.EmailBackend",
    },
}

# One JSON object per line by default, for log collectors; LOG_FORMAT=text overrides.
LOG_FORMAT = parse_log_format(LOG_FORMAT_OVERRIDE, default="json")
LOGGING = build_logging_config(
    level=LOG_LEVEL,
    json_output=LOG_FORMAT == "json",
    logger_levels=LOG_LEVEL_OVERRIDES,
    gunicorn_access=GUNICORN_ACCESS_LOG,
    time_zone=LOG_TIME_ZONE,
)

# Fail at startup, naming every missing variable, rather than run on dev defaults.
env.check_required()
