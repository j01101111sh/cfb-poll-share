"""Factory for post reports."""

import factory
from factory.django import DjangoModelFactory

from accounts.tests.factories import UserFactory
from forum.models import PostReport, ReportReason
from forum.tests.factories.post import PostFactory


class PostReportFactory(DjangoModelFactory[PostReport]):
    """Build an open spam report from a new member."""

    class Meta:
        """Factory options."""

        model = PostReport

    post = factory.SubFactory(PostFactory)
    reporter = factory.SubFactory(UserFactory)
    reason = ReportReason.SPAM
