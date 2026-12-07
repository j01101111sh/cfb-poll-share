"""Management command that records real CFBD responses as test fixtures."""

import logging
from argparse import ArgumentParser
from pathlib import Path
from typing import override

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from stats.services import cfbd_recording
from stats.services.cfbd_client import build_client
from stats.services.cfbd_errors import CfbdNotConfiguredError, CfbdRequestError

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    """Record one real response per endpoint the syncs use."""

    help = (
        "Request each CFBD endpoint the syncs use once for --season, keep a "
        "small varied sample as a fixture in core/tests/fixtures/cfbd/ and "
        "write recorded_manifest.json. Costs 15 CFBD calls. --dry-run lists "
        "the requests without sending them."
    )

    @override
    def add_arguments(self, parser: ArgumentParser) -> None:
        """Add the season and mode flags."""
        parser.add_argument(
            "--season", type=int, required=True, help="Season to record, e.g. 2025."
        )
        parser.add_argument(
            "--dry-run", action="store_true", help="List the requests and stop."
        )
        parser.add_argument(
            "--output-dir",
            type=Path,
            default=Path(settings.BASE_DIR) / "core" / "tests" / "fixtures" / "cfbd",
            help="Where to write the fixtures (default: the test fixtures folder).",
        )
        parser.add_argument(
            "--only",
            help="Comma-separated fixture names to record (see --dry-run).",
        )

    @override
    def handle(self, *args: object, **options: object) -> None:
        """List or send the requests, then report what was written."""
        season = options["season"]
        if not isinstance(season, int):
            raise CommandError("--season must be a year")
        specs = cfbd_recording.build_specs(season)
        only_raw = options.get("only")
        only = (
            frozenset(n.strip() for n in str(only_raw).split(",") if n.strip())
            if only_raw
            else None
        )
        if only is not None and (unknown := only - {s.name for s in specs}):
            raise CommandError(f"Unknown fixture names: {', '.join(sorted(unknown))}")
        planned = [s for s in specs if only is None or s.name in only]
        for spec in planned:
            self.stdout.write(f"{spec.name}: GET {spec.endpoint} {dict(spec.params)}")
        self.stdout.write(f"{len(planned)} CFBD calls.")
        if options["dry_run"]:
            return
        out_dir = options["output_dir"]
        if not isinstance(out_dir, Path):
            raise CommandError("--output-dir must be a path")
        try:
            with build_client(max_retries=0) as client:
                recorded = cfbd_recording.record_all(client, season, out_dir, only=only)
        except CfbdNotConfiguredError as error:
            raise CommandError(
                "No CFBD API key. Set CFBD_API_KEY or save one in the admin."
            ) from error
        except CfbdRequestError as error:
            raise CommandError(str(error)) from error
        for item in recorded:
            self.stdout.write(
                f"wrote {item.name}.json ({item.records_kept} of {item.records_total})"
            )
        self.stdout.write(
            f"Done: {len(recorded)} calls. Review `git diff`, then commit {out_dir}."
        )
