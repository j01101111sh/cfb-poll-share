"""Factory for invites."""

from datetime import timedelta

import factory
from django.utils import timezone
from factory.django import DjangoModelFactory

from accounts.models import Invite
from accounts.services.reset_links import hash_token
from accounts.tests.factories.user import UserFactory


class InviteFactory(DjangoModelFactory[Invite]):
    """Build a single-use invite that expires in a week.

    The token that redeems it is not stored, so pass ``token="..."`` when a
    test needs to know it. Use ``max_uses=None`` for an unlimited invite.
    """

    class Meta:
        """Factory options."""

        model = Invite
        exclude = ("token",)

    token = factory.Sequence(lambda n: f"invite-token-{n}")
    created_by = factory.SubFactory(UserFactory)
    token_hash = factory.LazyAttribute(lambda invite: hash_token(invite.token))
    max_uses = 1
    expires_at = factory.LazyFunction(lambda: timezone.now() + timedelta(days=7))
