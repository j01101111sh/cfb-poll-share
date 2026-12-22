"""The project's custom user model."""

from typing import TYPE_CHECKING, override
from zoneinfo import available_timezones

from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.db import models

if TYPE_CHECKING:
    from django.db.models.manager import RelatedManager


def validate_time_zone(value: str) -> None:
    """Reject anything that is not an IANA time zone name such as ``Europe/Paris``."""
    if value not in available_timezones():
        raise ValidationError(f"{value!r} is not a known time zone.", code="invalid")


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
    # Display only: kickoffs and every other datetime stay stored as UTC.
    time_zone = models.CharField(
        max_length=64,
        blank=True,
        default="",
        validators=[validate_time_zone],
        help_text="Times on the site are shown in this zone. Leave empty to "
        "follow the site's time zone.",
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
