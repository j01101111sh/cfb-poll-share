"""Settings for the test suite (pytest uses these)."""

import os

from config.database import pin_host_address

# The settings below read these at import, before any fixture runs. A Codespace or
# dev container sets them for the dev server; the tests assume the defaults.
for _ambient in (
    "APP_BASE_URL",
    "EXTRA_ALLOWED_HOSTS",
    "DEV_SEED_RELEASE",
    "DEV_SEED_TOKEN",
    "ADMIN_USERNAME",
    "ADMIN_PASSWORD",
):
    os.environ.pop(_ambient, None)
del _ambient

from config.settings.base import *  # noqa: E402, F403  # must follow the env cleanup above
from config.settings.base import TASK_QUEUES  # noqa: E402  # must follow the env cleanup above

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

# django-zeal reports N+1 queries (docs/testing.md). The middleware goes before
# the sessions one, so session and user loads count as part of the request. A
# threshold of 1 reports every lazy query; ``core.tests.support.n_plus_one``
# decides which of them repeat within one call of the application.
INSTALLED_APPS = [*INSTALLED_APPS, "zeal"]  # noqa: F405  # defined in base
_SESSIONS = "django.contrib.sessions.middleware.SessionMiddleware"
MIDDLEWARE = [
    name
    for current in MIDDLEWARE
    for name in (
        ("zeal.middleware.zeal_middleware", current)
        if current == _SESSIONS
        else (current,)
    )
]
ZEAL_RAISE = False
ZEAL_NPLUSONE_THRESHOLD = 1
