"""Settings for the test suite (pytest uses these)."""

from config.database import pin_host_address
from config.settings.base import *  # noqa: F403  # settings modules extend base
from config.settings.base import TASK_QUEUES

# pytest-socket blocks DNS during tests, and psycopg would otherwise look up the
# database host on every new connection. Resolve it once, here.
DATABASES = {"default": pin_host_address(DATABASES["default"])}  # noqa: F405  # defined in base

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

# Tasks run in-process as soon as they are enqueued. Tests that assert on what
# was enqueued use the `enqueued_tasks` fixture, which swaps in DummyBackend.
# Tests about django-tasks-db itself or the scheduler override TASKS again.
TASKS = {
    "default": {
        "BACKEND": "django.tasks.backends.immediate.ImmediateBackend",
        "QUEUES": TASK_QUEUES,
    },
}

# Most tests load pages with no admin in the database, which the setup redirect
# would send to /setup/. Tests of that redirect add the middleware back.
MIDDLEWARE = [m for m in MIDDLEWARE if not m.endswith("SetupRedirectMiddleware")]  # noqa: F405  # defined in base

# django_coverage_plugin measures templates only when template debugging is on.
TEMPLATES[0]["OPTIONS"]["debug"] = True  # noqa: F405  # defined in base

# Nothing is collected into STATIC_ROOT in tests, so WhiteNoise looks files up
# per request (as with DEBUG on) instead of warning that the directory is missing.
WHITENOISE_AUTOREFRESH = True

# A fixed key so encrypted settings work in tests. It protects nothing real.
FIELD_ENCRYPTION_KEY = "dGVzdC1maWVsZC1lbmNyeXB0aW9uLWtleS0hISEhISE="
