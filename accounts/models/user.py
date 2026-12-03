"""The project's custom user model."""

from typing import TYPE_CHECKING, override

from django.contrib.auth.models import AbstractUser
from django.db import models

if TYPE_CHECKING:
    from django.db.models.manager import RelatedManager


class User(AbstractUser):
    """A person who can sign in.

    Extends Django's ``AbstractUser`` so that profile fields can be added later
    without swapping the user model, which Django cannot do once tables exist.
    Always refer to it through ``settings.AUTH_USER_MODEL`` or
    ``get_user_model()``, never Django's default ``auth.User``.
    """

    display_name = models.CharField(
        max_length=150,
        blank=True,
        help_text="Name shown to other members. Falls back to the username.",
    )
    # Who sent the invite this account was created from. Null for the first
    # admin and for accounts made by staff, and kept null if the inviter is
    # deleted so that the invitee's account survives.
    invited_by = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="invited_users",
    )

    # Reverse side of ``invited_by``, declared so the type checker knows it.
    invited_users: RelatedManager[User]

    @property
    def public_name(self) -> str:
        """Return the display name, or the username when none is set."""
        return self.display_name or self.username

    @override
    def __str__(self) -> str:
        """Return the name shown to other members."""
        return self.public_name
