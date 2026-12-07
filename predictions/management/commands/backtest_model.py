"""Management command that backtests a ranking recipe on a past season."""

import logging
from argparse import ArgumentParser
from typing import override

from django.core.management.base import BaseCommand, CommandError

from predictions.services import backtest
from predictions.services.metrics import MetricResult
from rankings.models import RankingConfig
from stats.services import backfill

logger = logging.getLogger(__name__)


def _fmt(result: MetricResult, digits: int = 4) -> str:
    """Format a metric with its sample size, or ``n/a`` when it has none."""
    if result.value is None:
        return "n/a (n=0)"
    return f"{result.value:.{digits}f} (n={result.n})"


class Command(BaseCommand):
    """Run a calibration backtest. Never calls CFBD and never saves anything."""

    help = (
        "Backtest a ranking on a past season: Brier score, log loss and margin "
        "MAE, with k and sigma fitted on earlier seasons. Results are labelled "
        "Backtest and are not stored. Seasons that are not loaded are priced "
        "with the backfill planner; this command never calls CFBD."
    )

    @override
    def add_arguments(self, parser: ArgumentParser) -> None:
        """Add the ranking, season and fit options."""
        parser.add_argument(
            "--ranking",
            required=True,
            help="Ranking share slug. Write --ranking=<slug>: a slug may start with -.",
        )
        parser.add_argument("--season", required=True, type=int)
        parser.add_argument(
            "--history",
            help="Earlier seasons to fit on, like 2020-2023. Default: loaded ones.",
        )
        parser.add_argument(
            "--hfa", type=float, default=backtest.DEFAULT_HFA, help="HFA in points."
        )

    @override
    def handle(self, *args: object, **options: object) -> None:
        """Price any missing seasons, then run and print the backtest."""
        season = int(str(options["season"]))
        try:
            config = RankingConfig.objects.get(slug=str(options["ranking"]))
        except RankingConfig.DoesNotExist as error:
            raise CommandError(
                f"No ranking with slug {options['ranking']!r}."
            ) from error
        history: list[int] | None = None
        if options["history"]:
            try:
                history = backfill.parse_seasons(str(options["history"]))
            except backfill.SeasonSpecError as error:
                raise CommandError(str(error)) from error
        needed = [season, *(history if history is not None else [])]
        missing = [s for s in needed if not backtest.has_games(s)]
        if missing:
            self._print_cost(missing)
        if season in missing:
            raise CommandError(
                f"Season {season} has no finished games. Backfill it first."
            )
        report = backtest.run_backtest(
            config, season, history=history, hfa=float(str(options["hfa"]))
        )
        self._print_report(report)

    def _print_cost(self, missing: list[int]) -> None:
        """Print what loading ``missing`` seasons would cost; nothing is run."""
        plan = backfill.build_plan(missing)
        seasons = ",".join(str(s) for s in sorted(missing))
        self.stdout.write(
            f"Not loaded: {seasons}. Loading them would cost {plan.total_calls} "
            f"CFBD calls ({plan.remaining} left this month, {plan.spendable} usable "
            f"before the reserve). Run cfbd_backfill --seasons <range> to load them. "
            "This command makes no CFBD calls."
        )

    def _print_report(self, report: backtest.BacktestReport) -> None:
        """Write the labelled report."""
        p = report.params
        source = "fitted" if p.fitted else "documented defaults (too little history)"
        write = self.stdout.write
        write(f"{report.label}: season {report.season} (not a forward result)")
        write(f"Fit on seasons {list(report.training_seasons)}: {source}")
        write(
            f"  k={p.k:.4f} points per composite unit, HFA={p.hfa}, "
            f"sigma={p.sigma:.2f} points ({report.training_games} games)"
        )
        write(f"Games: {report.games} forecast, {report.skipped_games} skipped")
        write(f"  Straight-up accuracy {_fmt(report.straight_up)}")
        write(f"  Brier score          {_fmt(report.brier)} (0.25 = coin flip)")
        write(f"  Log loss             {_fmt(report.log_loss)} (0.693 = coin flip)")
        write(f"  Margin MAE           {_fmt(report.margin_mae, 2)} points")
        if report.unavailable:
            write(f"Left out (no game-level data): {', '.join(report.unavailable)}")
