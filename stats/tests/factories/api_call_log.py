"""Factory for logged CFBD requests."""

from datetime import UTC, datetime

import factory
from factory.django import DjangoModelFactory

from stats.models import ApiCallLog


class ApiCallLogFactory(DjangoModelFactory[ApiCallLog]):
    """Build a successful ``/games`` request."""

    class Meta:
        """Factory options."""

        model = ApiCallLog

    requested_at = datetime(2026, 12, 3, 6, 20, tzinfo=UTC)
    endpoint = "/games"
    params = factory.LazyFunction(lambda: {"year": 2026, "week": 1})
    status_code = 200
    outcome = ApiCallLog.Outcome.OK
    attempt = 1
    duration_ms = 120
    response_bytes = 2048
