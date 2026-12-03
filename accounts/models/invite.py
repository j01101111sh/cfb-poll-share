"""An invite link that lets someone create an account."""

from datetime import datetime
from typing import TYPE_CHECKING, override

from django.conf import settings
from django.db import models

if TYPE_CHECKING:
    from django.db.models.manager import RelatedManager

    from accounts.models.invite_redemption import InviteRedemption


class Invite(models.Model):
    """One issued invite.

    The link is a bearer secret, so it is stored like a password: only the
    SHA-256 hash of the token is saved. The token exists only in the URL shown
    once when the invite is created.
    """

    token_hash = models.CharField(max_length=64, unique=True, editable=False)
    # Kept null if the creator is deleted, so the invite and its redemptions survive.
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_invites",
    )
    # Null means unlimited; 1 is a single-use invite.
    max_uses = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="How many accounts this invite can create. Blank for unlimited.",
    )
    use_count = models.PositiveIntegerField(default=0, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    note = models.CharField(
        max_length=200,
        blank=True,
        help_text="Who the invite is for. Only admins see this.",
    )

    # Reverse side of ``InviteRedemption.invite``, declared for the type checker.
    redemptions: RelatedManager[InviteRedemption]

    class Meta:
        """Model options."""

        # Who may create and revoke invites on the management page.
        permissions = [  # noqa: RUF012  # Django's own Meta pattern
            ("manage_invites", "Can create and revoke invites"),
        ]
        constraints = [  # noqa: RUF012  # Django's own Meta pattern
            models.CheckConstraint(
                condition=models.Q(max_uses__isnull=True) | models.Q(max_uses__gte=1),
                name="invite_max_uses_positive",
            ),
        ]

    @override
    def __str__(self) -> str:
        """Describe the invite without anything that could redeem it."""
        return f"Invite {self.pk} (expires {self.expires_at:%Y-%m-%d %H:%M})"

    def is_usable(self, now: datetime) -> bool:
        """Return whether the invite can create an account at ``now``."""
        if self.revoked_at is not None or self.expires_at <= now:
            return False
        return self.max_uses is None or self.use_count < self.max_uses
