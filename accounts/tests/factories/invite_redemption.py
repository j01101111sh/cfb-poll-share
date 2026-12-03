"""Factory for invite redemptions."""

import factory
from factory.django import DjangoModelFactory

from accounts.models import InviteRedemption
from accounts.tests.factories.invite import InviteFactory
from accounts.tests.factories.user import UserFactory


class InviteRedemptionFactory(DjangoModelFactory[InviteRedemption]):
    """Build a redemption linking a new user to a new invite.

    This does not bump ``Invite.use_count``; use ``redeem_invite`` for that.
    """

    class Meta:
        """Factory options."""

        model = InviteRedemption

    invite = factory.SubFactory(InviteFactory)
    user = factory.SubFactory(UserFactory)
