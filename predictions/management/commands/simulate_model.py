"""Management command that simulates a model as of a past week (#521)."""

import logging
from argparse import ArgumentParser
from typing import override

from django.core.management.base import BaseCommand, CommandError

from predictions.models import PredictiveModel
from predictions.services.simulation_estimates import (
    SimulationError,
    estimate_from_week,
)
from predictions.services.simulation_grading import grade_simulation

logger = logging.getLogger(__name__)


def _fmt(value: float | None, n: int) -> str:
    """Format a metric with its sample size, or ``n/a`` when it has none."""
    return "n/a (n=0)" if value is None else f"{value:.4f} (n={n})"


class Command(BaseCommand):
    """Simulate a model frozen at a past week. Calls no CFBD and saves nothing."""

    help = (
        "Freeze a model at the start of a past week, estimate every later "
        "regular-season game from that one rating and compare with the finals. "
        "Labelled 'Simulation, not a tracked pick'; nothing is stored."
    )

    @override
    def add_arguments(self, parser: ArgumentParser) -> None:
        """Add the model, season and week."""
        parser.add_argument(
            "--model", required=True, help="Model slug. Write --model=<slug>."
        )
        parser.add_argument("--season", required=True, type=int)
        parser.add_argument("--week", required=True, type=int)

    @override
    def handle(self, *args: object, **options: object) -> None:
        """Run the two steps and print the summary."""
        try:
            model = PredictiveModel.objects.get(slug=str(options["model"]))
        except PredictiveModel.DoesNotExist as error:
            raise CommandError(f"No model with slug {options['model']!r}.") from error
        try:
            estimates = estimate_from_week(
                model, int(str(options["season"])), int(str(options["week"]))
            )
        except SimulationError as error:
            raise CommandError(str(error)) from error
        report = grade_simulation(estimates)
        out = self.stdout.write
        out(
            f"{estimates.label}: {model.slug}, season {estimates.season}, from week {estimates.week}"
        )
        out(
            f"Teams rated: {estimates.teams_rated}; games: {len(report.rows)}; not final: {report.pending}"
        )
        out(f"Straight up: {_fmt(report.straight_up.value, report.straight_up.n)}")
        out(f"Brier: {_fmt(report.brier.value, report.brier.n)}")
        out(f"Log loss: {_fmt(report.log_loss.value, report.log_loss.n)}")
        out(f"Margin MAE: {_fmt(report.margin_mae.value, report.margin_mae.n)}")
        out(
            f"Vegas SU: {_fmt(report.vegas_straight_up.value, report.vegas_straight_up.n)}"
        )
        out(f"AP SU: {_fmt(report.poll_straight_up.value, report.poll_straight_up.n)}")
