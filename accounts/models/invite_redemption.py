"""The record that an invite created an account."""

from typing import override

from django.conf import settings
from django.db import models

from accounts.models.invite import Invite


class InviteRedemption(models.Model):
    """One use of an invite, linked to the account it created."""

    invite = models.ForeignKey(
        Invite,
        on_delete=models.CASCADE,
        related_name="redemptions",
    )
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="invite_redemption",
    )
    redeemed_at = models.DateTimeField(auto_now_add=True)

    @override
    def __str__(self) -> str:
        """Describe the redemption by ids only."""
        return f"Invite {self.invite_id} used for user {self.user_id}"
