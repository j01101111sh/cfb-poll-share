"""Factory for worker heartbeats."""

from datetime import UTC, datetime

import factory
from factory.django import DjangoModelFactory

from core.models import WorkerHeartbeat


class WorkerHeartbeatFactory(DjangoModelFactory[WorkerHeartbeat]):
    """Build a heartbeat for a uniquely named worker."""

    class Meta:
        """Factory options."""

        model = WorkerHeartbeat

    worker_id = factory.Sequence(lambda n: f"worker-{n}")
    last_run_at = datetime(2026, 12, 3, 6, 15, tzinfo=UTC)
