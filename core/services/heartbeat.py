"""Record and read worker heartbeats, which show that a task worker is alive."""

import logging
from datetime import datetime

from core.models import WorkerHeartbeat

logger = logging.getLogger(__name__)


def record_heartbeat(worker_id: str, now: datetime) -> None:
    """Store ``now`` as the last time ``worker_id`` ran a task."""
    WorkerHeartbeat.objects.update_or_create(
        worker_id=worker_id, defaults={"last_run_at": now}
    )
    logger.debug("Recorded heartbeat for worker %s", worker_id)


def last_heartbeat_at() -> datetime | None:
    """Return the most recent heartbeat from any worker, or None if there is none."""
    latest = WorkerHeartbeat.objects.order_by("-last_run_at").first()
    return None if latest is None else latest.last_run_at
