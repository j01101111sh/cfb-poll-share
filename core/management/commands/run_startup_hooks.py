"""Management command that runs the startup hooks outside a container start."""

import logging
from typing import override

from django.conf import settings
from django.core.management.base import BaseCommand

from core.services.startup import advisory_lock, run_startup_hooks

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    """Run ``settings.STARTUP_HOOKS`` once, as the entrypoint does after migrating."""

    help = (
        "Run the startup hooks (stat seed, first-admin setup or token, forum "
        "categories). Idempotent. Use it after resetting a dev database."
    )

    @override
    def handle(self, *args: object, **options: object) -> None:
        """Run every hook under the same advisory lock the entrypoint uses."""
        with advisory_lock():
            run_startup_hooks(settings.STARTUP_HOOKS)
        self.stdout.write("Startup hooks done.")
