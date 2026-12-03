"""Settings for the test suite (pytest uses these)."""

from config.settings.base import *  # noqa: F403  (settings modules extend base)

# Tests run against PostgreSQL from DATABASE_URL, but never need Redis.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
    },
}

# A fast hasher keeps user-creating tests quick. Never use it outside tests.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

MAILERS = {
    "default": {
        "BACKEND": "django.core.mail.backends.locmem.EmailBackend",
    },
}
