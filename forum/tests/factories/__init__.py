"""factory_boy factories for the forum app, one module per model."""

from forum.tests.factories.category import CategoryFactory
from forum.tests.factories.post import PostFactory
from forum.tests.factories.post_report import PostReportFactory
from forum.tests.factories.thread import ThreadFactory

__all__ = ["CategoryFactory", "PostFactory", "PostReportFactory", "ThreadFactory"]
