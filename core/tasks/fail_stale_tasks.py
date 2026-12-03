"""Task that marks tasks left running by a dead worker as failed."""

from datetime import timedelta

from django.conf import settings
from django.tasks import task
from django.utils import timezone

from core.services.stale_tasks import fail_stale_running_tasks


@task()
def fail_stale_tasks() -> int:
    """Fail RUNNING tasks older than their queue's timeout; return how many."""
    timeouts = {
        queue_name: timedelta(minutes=minutes)
        for queue_name, minutes in settings.TASK_RUNNING_TIMEOUT_MINUTES.items()
    }
    return len(fail_stale_running_tasks(timezone.now(), timeouts))
