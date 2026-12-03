"""Factory for password reset links."""

from datetime import timedelta

import factory
from django.utils import timezone
from factory.django import DjangoModelFactory

from accounts.models import PasswordResetLink
from accounts.services.reset_links import hash_token
from accounts.tests.factories.user import UserFactory


class PasswordResetLinkFactory(DjangoModelFactory[PasswordResetLink]):
    """Build an unused link that expires in a day.

    The token that redeems it is not stored, so pass ``token="..."`` through
    ``PasswordResetLinkFactory(token=...)`` when a test needs to know it.
    """

    class Meta:
        """Factory options."""

        model = PasswordResetLink
        exclude = ("token",)

    token = factory.Sequence(lambda n: f"test-token-{n}")
    user = factory.SubFactory(UserFactory)
    token_hash = factory.LazyAttribute(lambda link: hash_token(link.token))
    expires_at = factory.LazyFunction(lambda: timezone.now() + timedelta(hours=24))
