"""A single-use link that lets someone set a new password."""

from datetime import datetime
from typing import override

from django.conf import settings
from django.db import models


class PasswordResetLink(models.Model):
    """One issued password reset link.

    Only the SHA-256 hash of the token is stored, so a database leak or an
    admin screen cannot be used to take over an account. The token itself
    exists only in the link handed to the person.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="password_reset_links",
    )
    token_hash = models.CharField(max_length=64, unique=True, editable=False)
    # Staff who issued the link. Null when the person asked for it by email.
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)

    @override
    def __str__(self) -> str:
        """Describe the link without anything that could redeem it."""
        return f"Reset link for user {self.user_id} (expires {self.expires_at:%Y-%m-%d %H:%M})"

    def is_usable(self, now: datetime) -> bool:
        """Return whether the link is unused and not yet expired at ``now``."""
        return self.used_at is None and self.expires_at > now
