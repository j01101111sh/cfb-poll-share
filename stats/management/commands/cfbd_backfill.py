"""Management command that prices and starts a historical CFBD backfill."""

import logging
from argparse import ArgumentParser
from typing import override

from django.core.management.base import CommandError

from core.log.command_file import FileLoggedCommand
from core.services.progress_bar import reporter_for
from stats.services import backfill
from stats.tasks.backfill import run_backfill as run_backfill_task

logger = logging.getLogger(__name__)


class Command(FileLoggedCommand):
    """Show the call plan for extra seasons, then run it in the background."""

    help = (
        "Backfill earlier seasons. --dry-run prints the per-resource, per-season "
        "CFBD call plan beside the remaining quota. A real run asks for "
        "confirmation (or --yes) and stops before the quota reserve."
    )

    @override
    def add_arguments(self, parser: ArgumentParser) -> None:
        """Add the seasons and mode flags."""
        parser.add_argument(
            "--seasons", required=True, help="For example 2022-2025 or 2021,2023-2024."
        )
        parser.add_argument(
            "--dry-run", action="store_true", help="Print the plan only."
        )
        parser.add_argument(
            "--yes", action="store_true", help="Confirm without prompting."
        )
        parser.add_argument(
            "--foreground",
            action="store_true",
            help="Run here instead of handing the work to the worker.",
        )
        parser.add_argument(
            "--status", action="store_true", help="Print progress and exit."
        )

    @override
    def handle(self, *args: object, **options: object) -> None:
        """Print the plan or progress, or confirm and start the backfill."""
        try:
            seasons = backfill.parse_seasons(str(options["seasons"]))
        except backfill.SeasonSpecError as error:
            raise CommandError(str(error)) from error
        if options["status"]:
            self._print_progress(seasons)
            return
        plan = backfill.build_plan(seasons)
        self._print_plan(plan)
        if options["dry_run"]:
            return
        if plan.total_calls == 0:
            self.stdout.write("Nothing to do: every season is already loaded.")
            return
        if not plan.fits:
            raise CommandError(
                f"The plan needs {plan.total_calls} calls but only {plan.spendable} "
                "fit before the reserve. Pick fewer seasons or wait for the reset."
            )
        if not options["yes"] and not self._confirmed(plan.total_calls):
            raise CommandError("Not confirmed; nothing was run.")
        if options["foreground"]:
            result = self._run_with_progress(seasons)
            self.stdout.write(result.stopped or "Backfill finished.")
            return
        run_backfill_task.enqueue(seasons=seasons)
        logger.info("Backfill of %s enqueued", seasons)
        self.stdout.write(
            "Backfill started in the background. Check progress with the same "
            "command plus --status."
        )

    def _run_with_progress(self, seasons: list[int]) -> backfill.BackfillResult:
        """Run in the foreground, showing progress read back from ``SyncRun``."""
        reporter = reporter_for(self.stdout)

        def show(_run: object = None, *, force: bool = False) -> None:
            """Redraw from the database, which the orchestrator just saved."""
            state = backfill.backfill_progress(seasons)
            position = min(state.seasons_done + 1, state.seasons_total)
            label = (
                f"{state.current or 'finishing'}, season {position} of "
                f"{state.seasons_total}, {state.done}/{state.total} resources"
            )
            reporter.update(state.done, state.total, label, force=force)

        try:
            result = backfill.run_backfill(seasons, on_update=show)
            show(force=True)  # the last state, even if it was just drawn
            return result
        finally:
            reporter.finish()

    def _confirmed(self, calls: int) -> bool:
        """Ask the operator to type ``yes``; no terminal means no."""
        try:
            answer = input(f"Spend about {calls} CFBD calls? Type 'yes' to continue: ")
        except EOFError:
            return False
        return answer.strip().lower() == "yes"

    def _print_plan(self, plan: backfill.BackfillPlan) -> None:
        """Write the per-resource, per-season call plan and the quota."""
        for season in plan.seasons:
            note = " (already loaded, skipped)" if season.loaded else ""
            self.stdout.write(f"Season {season.season}{note}")
            for cost in season.resources:
                calls = 0 if season.loaded or cost.done else cost.calls
                done = " (finished, skipped)" if cost.done and not season.loaded else ""
                self.stdout.write(f"  {cost.resource:<20}{calls:>4} calls{done}")
            self.stdout.write(f"  {'total (with snapshot)':<20}{season.calls:>4} calls")
        self.stdout.write(
            f"Plan total: {plan.total_calls} calls. Quota: {plan.used} of "
            f"{plan.limit} used, {plan.remaining} left, {plan.spendable} usable "
            f"before the {plan.reserve}-call reserve."
        )
        if not plan.fits:
            self.stdout.write("This plan does NOT fit before the reserve.")

    def _print_progress(self, seasons: list[int]) -> None:
        """Write each season's state."""
        for row in backfill.progress(seasons):
            self.stdout.write(
                f"Season {row.season}: {row.state} "
                f"({len(row.finished_resources)}/{row.total_resources} resources)"
            )
