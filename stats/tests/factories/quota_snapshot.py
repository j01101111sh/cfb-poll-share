"""Factory for quota snapshots."""

from datetime import UTC, datetime

from factory.django import DjangoModelFactory

from stats.models import QuotaSnapshot


class QuotaSnapshotFactory(DjangoModelFactory[QuotaSnapshot]):
    """Build a daily snapshot of an untouched 1,000-call quota."""

    class Meta:
        """Factory options."""

        model = QuotaSnapshot

    taken_at = datetime(2026, 12, 3, 8, 0, tzinfo=UTC)
    source = QuotaSnapshot.Source.DAILY
    limit = 1000
    used = 0
    remaining = 1000
