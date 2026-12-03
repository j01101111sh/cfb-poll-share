"""Settings for the test suite (pytest uses these)."""

from config.settings.base import *  # noqa: F403  # settings modules extend base
from config.settings.base import TASK_QUEUES

# Tests run against PostgreSQL from DATABASE_URL, but never need Redis.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
    },
}

# Tasks run in-process as soon as they are enqueued. Tests about the database
# backend or the scheduler override TASKS with django-tasks-db.
TASKS = {
    "default": {
        "BACKEND": "django.tasks.backends.immediate.ImmediateBackend",
        "QUEUES": TASK_QUEUES,
    },
}

# A fast hasher keeps user-creating tests quick. Never use it outside tests.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

MAILERS = {
    "default": {
        "BACKEND": "django.core.mail.backends.locmem.EmailBackend",
    },
}
