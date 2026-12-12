"""Task that runs a queued web backtest (#500)."""

import logging

from django.tasks import task

from predictions.services.backtest_runs import execute_run

logger = logging.getLogger(__name__)


@task(queue_name="default")
def run_backtest(run_id: str) -> None:
    """Run the backtest named by ``run_id`` (a JSON-serializable string)."""
    logger.info("Running backtest %s", run_id)
    execute_run(run_id)
