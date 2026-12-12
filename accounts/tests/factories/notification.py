"""Factory for notifications."""

import factory
from factory.django import DjangoModelFactory

from accounts.models import Notification, NotificationKind
from accounts.tests.factories.user import UserFactory


class NotificationFactory(DjangoModelFactory[Notification]):
    """Build an unread forum-reply notification for a new user."""

    class Meta:
        """Factory options."""

        model = Notification

    recipient = factory.SubFactory(UserFactory)
    kind = NotificationKind.FORUM_REPLY
    title = factory.Sequence(lambda n: f"Something happened {n}")
    body = "Details."
    link = "/forum/"
