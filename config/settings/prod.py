"""Settings for production (the WSGI and ASGI entry points use these)."""

from config.env import env
from config.log_config import build_logging_config
from config.settings.base import *  # noqa: F403  # settings modules extend base
from config.settings.base import LOG_LEVEL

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

# One JSON object per line, for log collectors.
LOGGING = build_logging_config(level=LOG_LEVEL, json_output=True)

# Fail at startup, naming every missing variable, rather than run on dev defaults.
env.check_required()
