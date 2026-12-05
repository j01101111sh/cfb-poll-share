"""Factory for archived CFBD responses."""

from datetime import UTC, datetime

import factory
from factory.django import DjangoModelFactory

from stats.models import RawResponse
from stats.services.raw_archive import params_hash
from stats.tests.factories.api_call_log import ApiCallLogFactory
from stats.tests.factories.raw_body import RawBodyFactory


class RawResponseFactory(DjangoModelFactory[RawResponse]):
    """Build an archived ``/games`` response for 2026 week 1 with a new body."""

    class Meta:
        """Factory options."""

        model = RawResponse

    call = factory.SubFactory(ApiCallLogFactory)
    body = factory.SubFactory(RawBodyFactory)
    endpoint = "/games"
    params_hash = factory.LazyFunction(lambda: params_hash({"year": 2026, "week": 1}))
    season = 2026
    sha256 = factory.LazyAttribute(lambda o: o.body.sha256)
    fetched_at = datetime(2026, 12, 3, 6, 20, tzinfo=UTC)
