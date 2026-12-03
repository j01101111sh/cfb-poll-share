"""Startup hooks for tests of the container entrypoint and ``prepare_database``.

Each is idempotent, as every real hook must be, and the slow one records when it
ran so a test can show that two containers never prepare at the same time.
"""

import time

from django.contrib.auth.models import Group

SEED_GROUP_NAMES: tuple[str, ...] = ("startup-seed-a", "startup-seed-b")

# (start, end) of each run of ``slow_hook``, as monotonic seconds.
slow_hook_runs: list[tuple[float, float]] = []

NOT_CALLABLE = "a startup hook must be callable"


def seed_groups() -> None:
    """Create the seed groups if they are missing, like a real seed hook."""
    for name in SEED_GROUP_NAMES:
        Group.objects.get_or_create(name=name)


def slow_hook() -> None:
    """Take a moment, and record when it started and finished."""
    started = time.monotonic()
    time.sleep(0.3)
    slow_hook_runs.append((started, time.monotonic()))
