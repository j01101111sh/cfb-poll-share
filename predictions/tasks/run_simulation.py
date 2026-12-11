"""Task that runs a queued as-of-week simulation (#521)."""

import logging

from django.tasks import task

from predictions.services.simulation_runs import execute_run

logger = logging.getLogger(__name__)


@task(queue_name="default")
def run_simulation(run_id: str) -> None:
    """Run the simulation named by ``run_id`` (a JSON-serializable string)."""
    logger.info("Running simulation %s", run_id)
    execute_run(run_id)
