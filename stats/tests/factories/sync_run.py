"""Factory for sync runs."""

from datetime import UTC, datetime

from factory.django import DjangoModelFactory

from stats.models import SyncRun


class SyncRunFactory(DjangoModelFactory[SyncRun]):
    """Build a succeeded full-season sync run."""

    class Meta:
        """Factory options."""

        model = SyncRun

    kind = SyncRun.Kind.FULL
    season = 2026
    status = SyncRun.Status.SUCCEEDED
    started_at = datetime(2026, 12, 3, 6, 0, tzinfo=UTC)
    finished_at = datetime(2026, 12, 3, 6, 5, tzinfo=UTC)
