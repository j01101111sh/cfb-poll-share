"""Management command for the ``scheduler`` role: enqueue recurring jobs when due."""

import logging
import signal
import threading
from argparse import ArgumentParser
from types import FrameType
from typing import override

from django.conf import settings
from django.core.management.base import BaseCommand

from core.services.scheduler import run_forever, tick
from core.services.schedules import load_recurring_jobs

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    """Run the scheduler loop until SIGTERM or SIGINT."""

    help = "Enqueue recurring jobs when they are due. Safe to run more than once."

    @override
    def add_arguments(self, parser: ArgumentParser) -> None:
        """Add ``--interval`` and ``--once``."""
        parser.add_argument(
            "--interval",
            type=float,
            default=None,
            help="Seconds between ticks (default: SCHEDULER_TICK_SECONDS).",
        )
        parser.add_argument(
            "--once",
            action="store_true",
            help="Run a single tick and exit.",
        )

    @override
    def handle(self, *args: object, **options: object) -> None:
        """Load the declared jobs, then tick once or until stopped."""
        jobs = load_recurring_jobs()
        if options["once"]:
            fired = tick(jobs)
            logger.info("Scheduler tick enqueued %d jobs", len(fired))
            return
        interval = options["interval"]
        interval_seconds = (
            float(settings.SCHEDULER_TICK_SECONDS)
            if not isinstance(interval, float)
            else interval
        )
        stop = threading.Event()

        def request_stop(signum: int, frame: FrameType | None) -> None:
            """Finish the current tick, then exit."""
            logger.info("Received %s; stopping", signal.strsignal(signum))
            stop.set()

        signal.signal(signal.SIGTERM, request_stop)
        signal.signal(signal.SIGINT, request_stop)
        run_forever(jobs, interval_seconds=interval_seconds, stop=stop)
