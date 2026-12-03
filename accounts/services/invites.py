"""Create invites and redeem them for new accounts."""

import logging
import secrets
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from django.db.models import F
from django.urls import reverse
from django.utils import timezone

from accounts.models import Invite, InviteRedemption, User
from accounts.services.reset_links import hash_token

logger = logging.getLogger(__name__)

# One message for every reason a token fails, so nobody can probe which
# tokens exist, expired or were used up.
INVALID_INVITE_MESSAGE = "This invite link is not valid."


class InvalidInviteError(Exception):
    """The token is unknown, expired, revoked or used up."""

    def __init__(self) -> None:
        """Carry the single message shown for every failure."""
        super().__init__(INVALID_INVITE_MESSAGE)


@dataclass(frozen=True, slots=True, kw_only=True)
class IssuedInvite:
    """A freshly created invite. ``token`` is the only copy of the secret."""

    invite: Invite
    token: str

    @property
    def path(self) -> str:
        """Return the site-relative path of the invite page."""
        return reverse("accounts:invite", kwargs={"token": self.token})

    @property
    def url(self) -> str:
        """Return the absolute invite URL to hand to the person."""
        base = str(settings.APP_BASE_URL)
        return base.rstrip("/") + self.path


def create_invite(
    *,
    created_by: User | None,
    expires_in: timedelta,
    max_uses: int | None = 1,
    note: str = "",
) -> IssuedInvite:
    """Create an invite and return it with its token.

    Args:
        created_by: Who made the invite; becomes ``invited_by`` on new accounts.
        expires_in: How long the invite works from now.
        max_uses: ``1`` for single-use, ``N``, or ``None`` for unlimited.
        note: Free text for admins about who the invite is for.

    Raises:
        ValueError: If ``max_uses`` is below 1 or ``expires_in`` is not positive.
    """
    if max_uses is not None and max_uses < 1:
        raise ValueError("max_uses must be at least 1, or None for unlimited.")
    if expires_in <= timedelta(0):
        raise ValueError("expires_in must be positive.")
    token = secrets.token_urlsafe(32)
    invite = Invite.objects.create(
        token_hash=hash_token(token),
        created_by=created_by,
        max_uses=max_uses,
        expires_at=timezone.now() + expires_in,
        note=note,
    )
    logger.info(
        "Invite created: invite_id=%s created_by=%s max_uses=%s",
        invite.pk,
        created_by.pk if created_by else "-",
        max_uses if max_uses is not None else "unlimited",
    )
    return IssuedInvite(invite=invite, token=token)


def find_usable_invite(token: str) -> Invite | None:
    """Return the invite for ``token`` if it can still be used, else ``None``.

    For showing the sign-up page. It does not reserve a use; ``redeem_invite``
    is what decides.
    """
    invite = Invite.objects.filter(token_hash=hash_token(token)).first()
    if invite is None or not invite.is_usable(timezone.now()):
        return None
    return invite


def redeem_invite(
    token: str,
    *,
    username: str,
    email: str,
    password: str,
    display_name: str = "",
) -> User:
    """Create an account from an invite and record the redemption.

    The invite row is locked for the whole step, so two simultaneous uses of a
    single-use invite create exactly one account. Everything is one
    transaction: if the user's details are rejected, the use is not counted.

    Raises:
        InvalidInviteError: If the token is unknown, expired, revoked or used up.
        django.core.exceptions.ValidationError: If the username, email or
            password is not acceptable.
    """
    with transaction.atomic():
        invite = (
            Invite.objects.select_for_update()
            .filter(token_hash=hash_token(token))
            .first()
        )
        if invite is None or not invite.is_usable(timezone.now()):
            logger.warning("Invite redemption refused")
            raise InvalidInviteError

        user = User(
            username=username,
            email=email,
            display_name=display_name,
            invited_by=invite.created_by,
        )
        user.full_clean(exclude=["password"])
        validate_password(password, user)
        user.set_password(password)
        user.save()

        InviteRedemption.objects.create(invite=invite, user=user)
        Invite.objects.filter(pk=invite.pk).update(use_count=F("use_count") + 1)
    logger.info("Invite redeemed: invite_id=%s user_id=%s", invite.pk, user.pk)
    return user
