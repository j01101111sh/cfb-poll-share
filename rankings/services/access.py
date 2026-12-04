"""Who may see, edit, delete and hide a ranking.

Every rule lives here so views, search and exports cannot drift apart.
``link_only`` means unlisted: such a ranking opens by its permalink but is left
out of every list, search and export, whoever asks.
"""

import logging

from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied
from django.db.models import QuerySet

from rankings.models import RankingConfig, Visibility

logger = logging.getLogger(__name__)

# Views pass ``request.user``, which is an ``AnonymousUser`` before sign-in.
type Actor = AbstractBaseUser | AnonymousUser | None


def _signed_in(user: Actor) -> bool:
    """Return whether ``user`` is an active, signed-in member."""
    return user is not None and bool(user.is_authenticated and user.is_active)


def is_owner(user: Actor, config: RankingConfig) -> bool:
    """Return whether ``user`` owns ``config`` (a deleted owner owns nothing)."""
    return bool(_signed_in(user) and config.owner_id == getattr(user, "pk", None))


def is_staff(user: Actor) -> bool:
    """Return whether ``user`` is active staff."""
    return _signed_in(user) and bool(getattr(user, "is_staff", False))


def can_view(user: Actor, config: RankingConfig) -> bool:
    """Return whether ``user`` may open ``config`` by its permalink.

    Anonymous visitors see nothing. A hidden ranking stays open to its owner
    and to staff, so the owner can see why it vanished.
    """
    if not _signed_in(user):
        return False
    if config.hidden_by_staff:
        return is_owner(user, config) or is_staff(user)
    return True


def can_edit(user: Actor, config: RankingConfig) -> bool:
    """Return whether ``user`` may change ``config``: its owner only."""
    return is_owner(user, config)


def can_delete(user: Actor, config: RankingConfig) -> bool:
    """Return whether ``user`` may delete ``config``: its owner only."""
    return is_owner(user, config)


def can_hide(user: Actor, config: RankingConfig) -> bool:
    """Return whether ``user`` may hide or unhide ``config``: staff only."""
    return is_staff(user)


def require_view(user: Actor, config: RankingConfig) -> None:
    """Raise ``PermissionDenied`` unless ``user`` may open ``config``."""
    if not can_view(user, config):
        raise PermissionDenied


def require_edit(user: Actor, config: RankingConfig) -> None:
    """Raise ``PermissionDenied`` unless ``user`` may edit ``config``."""
    if not can_edit(user, config):
        raise PermissionDenied


def require_delete(user: Actor, config: RankingConfig) -> None:
    """Raise ``PermissionDenied`` unless ``user`` may delete ``config``."""
    if not can_delete(user, config):
        raise PermissionDenied


def listed_rankings(user: Actor) -> QuerySet[RankingConfig]:
    """Return the rankings that may appear in lists, search and exports.

    Only visible ``instance_public`` rankings, and only for signed-in members.
    Use this, not ``RankingConfig.objects``, for anything that enumerates
    rankings. ``link_only`` rankings never appear here, not even the viewer's own.
    """
    if not _signed_in(user):
        return RankingConfig.objects.none()
    return RankingConfig.objects.filter(
        visibility=Visibility.INSTANCE_PUBLIC, hidden_by_staff=False
    )


def owned_rankings(user: Actor) -> QuerySet[RankingConfig]:
    """Return ``user``'s own rankings for their private "my rankings" page.

    This page is the one list that may show ``link_only`` rankings, and only to
    their owner. Never use it for search or exports.
    """
    if not _signed_in(user):
        return RankingConfig.objects.none()
    return RankingConfig.objects.filter(owner_id=getattr(user, "pk", None))


def set_hidden(actor: Actor, config: RankingConfig, *, hidden: bool) -> None:
    """Hide or unhide ``config`` on behalf of staff member ``actor``."""
    if not can_hide(actor, config):
        raise PermissionDenied
    if config.hidden_by_staff == hidden:
        return
    config.hidden_by_staff = hidden
    config.save(update_fields=["hidden_by_staff", "updated_at"])
    logger.info(
        "Ranking %s %s by staff user %s",
        config.pk,
        "hidden" if hidden else "unhidden",
        getattr(actor, "pk", None),
    )
