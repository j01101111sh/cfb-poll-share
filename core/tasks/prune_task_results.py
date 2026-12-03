"""Task that deletes old finished task results."""

from io import StringIO

from django.conf import settings
from django.core.management import call_command
from django.tasks import task


@task()
def prune_task_results() -> None:
    """Delete finished results older than the configured retention, on every queue."""
    call_command(
        "prune_db_task_results",
        queue_name="*",
        min_age_days=settings.TASK_RESULTS_KEEP_DAYS,
        failed_min_age_days=settings.TASK_FAILED_RESULTS_KEEP_DAYS,
        # The command logs what it deleted; keep its stdout out of the worker's.
        stdout=StringIO(),
    )
