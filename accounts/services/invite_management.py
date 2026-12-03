"""What the invite management page does: presets, permission, list and revoke."""

import logging
from collections.abc import Sequence
from datetime import datetime, timedelta
from enum import StrEnum

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone

from accounts.models import Invite, User
from accounts.services.invites import IssuedInvite, create_invite

logger = logging.getLogger(__name__)

MANAGE_INVITES_PERMISSION = "accounts.manage_invites"

# "Never" is stored as a date this far away, because ``expires_at`` is required.
NEVER_EXPIRES = timedelta(days=36_500)

# Largest ``max_uses`` the form accepts, so a typo cannot mint a huge invite.
MAX_USES_LIMIT = 1_000


class ExpiryPreset(StrEnum):
    """The expiry choices on the create form."""

    ONE_DAY = "1d"
    SEVEN_DAYS = "7d"
    NEVER = "never"


EXPIRY_DURATIONS: dict[ExpiryPreset, timedelta] = {
    ExpiryPreset.ONE_DAY: timedelta(days=1),
    ExpiryPreset.SEVEN_DAYS: timedelta(days=7),
    ExpiryPreset.NEVER: NEVER_EXPIRES,
}

EXPIRY_LABELS: dict[ExpiryPreset, str] = {
    ExpiryPreset.ONE_DAY: "1 day",
    ExpiryPreset.SEVEN_DAYS: "7 days",
    ExpiryPreset.NEVER: "Never",
}


class InviteStatus(StrEnum):
    """Where an invite is in its life, as shown in the list."""

    ACTIVE = "Active"
    USED_UP = "Used up"
    EXPIRED = "Expired"
    REVOKED = "Revoked"


def can_manage_invites(user: User) -> bool:
    """Return whether ``user`` may create and revoke invites."""
    return bool(user.is_active and user.has_perm(MANAGE_INVITES_PERMISSION))


def _require_manager(actor: User) -> None:
    """Raise ``PermissionDenied`` unless ``actor`` may manage invites."""
    if not can_manage_invites(actor):
        logger.warning("Invite management refused: actor_id=%s", actor.pk)
        raise PermissionDenied


def invite_status(invite: Invite, now: datetime) -> InviteStatus:
    """Return the invite's status at ``now``; revoking outranks the rest."""
    if invite.revoked_at is not None:
        return InviteStatus.REVOKED
    if invite.expires_at <= now:
        return InviteStatus.EXPIRED
    if invite.max_uses is not None and invite.use_count >= invite.max_uses:
        return InviteStatus.USED_UP
    return InviteStatus.ACTIVE


def never_expires(invite: Invite) -> bool:
    """Return whether the invite was made with the "never" preset."""
    # created_at is set a moment after expires_at is computed, hence the day of slack.
    return invite.expires_at - invite.created_at >= NEVER_EXPIRES - timedelta(days=1)


def issue_invite(
    actor: User, *, preset: ExpiryPreset, max_uses: int, note: str
) -> IssuedInvite:
    """Create an invite on behalf of ``actor`` using an expiry preset.

    Raises:
        PermissionDenied: If ``actor`` lacks ``accounts.manage_invites``.
        ValueError: If ``max_uses`` is outside ``1..MAX_USES_LIMIT``.
    """
    _require_manager(actor)
    if not 1 <= max_uses <= MAX_USES_LIMIT:
        raise ValueError(f"max_uses must be between 1 and {MAX_USES_LIMIT}.")
    return create_invite(
        created_by=actor,
        expires_in=EXPIRY_DURATIONS[preset],
        max_uses=max_uses,
        note=note.strip(),
    )


def list_invites(actor: User) -> Sequence[Invite]:
    """Return every invite, newest first, for the management page.

    Raises:
        PermissionDenied: If ``actor`` lacks ``accounts.manage_invites``.
    """
    _require_manager(actor)
    return list(Invite.objects.select_related("created_by").order_by("-created_at"))


def revoke_invite(actor: User, invite_id: int) -> Invite | None:
    """Revoke an invite so its link stops working; revoking twice is harmless.

    Returns the invite, or ``None`` if it does not exist. Existing accounts
    made from the invite are untouched.

    Raises:
        PermissionDenied: If ``actor`` lacks ``accounts.manage_invites``.
    """
    _require_manager(actor)
    with transaction.atomic():
        invite = Invite.objects.select_for_update().filter(pk=invite_id).first()
        if invite is None:
            return None
        if invite.revoked_at is None:
            invite.revoked_at = timezone.now()
            invite.save(update_fields=["revoked_at"])
            logger.info("Invite revoked: invite_id=%s actor_id=%s", invite.pk, actor.pk)
    return invite
