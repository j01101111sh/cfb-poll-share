"""Who may read, post and moderate in the forum.

Every rule lives here so views, templates and exports cannot drift apart.
Anonymous visitors see nothing, as on the rankings pages. Staff (``is_staff``)
moderate; there is no per-category moderator role.
"""

import logging
from datetime import timedelta

from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied
from django.utils import timezone

from accounts.services.rate_limit import FailureLimit
from core.services import runtime_settings
from forum.models import Category, CategoryAccess, Thread

logger = logging.getLogger(__name__)

# Views pass ``request.user``, which is an ``AnonymousUser`` before sign-in.
type Actor = AbstractBaseUser | AnonymousUser | None

MIN_AGE_SETTING = "FORUM_MIN_ACCOUNT_AGE_MINUTES"
MAX_POSTS_SETTING = "FORUM_MAX_POSTS_PER_HOUR"
POST_WINDOW_SECONDS = 3600

READ_ONLY_MESSAGE = "This category is read-only. Only staff can post in it."
UNAVAILABLE_MESSAGE = "That category is not available."
LOCKED_MESSAGE = "This thread is locked, so it cannot take new replies."
NOT_SIGNED_IN_MESSAGE = "Sign in to post in the forum."


def is_signed_in(user: Actor) -> bool:
    """Return whether ``user`` is an active, signed-in member."""
    return user is not None and bool(user.is_authenticated and user.is_active)


def is_moderator(user: Actor) -> bool:
    """Return whether ``user`` is active staff and may moderate."""
    return is_signed_in(user) and bool(getattr(user, "is_staff", False))


def require_moderator(user: Actor) -> None:
    """Raise ``PermissionDenied`` unless ``user`` may moderate."""
    if not is_moderator(user):
        raise PermissionDenied("Only staff can moderate the forum.")


def can_read(user: Actor) -> bool:
    """Return whether ``user`` may open forum pages: signed-in members only."""
    return is_signed_in(user)


def can_view_category(user: Actor, category: Category) -> bool:
    """Return whether ``user`` may open ``category``; staff-only ones need staff."""
    if not can_read(user):
        return False
    return category.access != CategoryAccess.STAFF_ONLY or is_moderator(user)


def category_block_reason(user: Actor, category: Category) -> str | None:
    """Return why ``user`` cannot post in ``category``, or ``None`` when they can.

    Staff may post anywhere. Members cannot post in read-only categories and
    cannot even see staff-only ones.
    """
    if not can_view_category(user, category):
        return UNAVAILABLE_MESSAGE
    if category.access == CategoryAccess.READ_ONLY and not is_moderator(user):
        return READ_ONLY_MESSAGE
    return None


def can_view_thread(user: Actor, thread: Thread) -> bool:
    """Return whether ``user`` may open ``thread``; hidden ones are staff-only.

    A thread in a staff-only category is open to staff only.
    """
    if not can_view_category(user, thread.category):
        return False
    return not thread.is_hidden or is_moderator(user)


def _post_limit() -> FailureLimit:
    """Return the per-member posting limit, read fresh so admin edits apply."""
    return FailureLimit(
        scope="forum-post",
        max_failures=runtime_settings.get_int(MAX_POSTS_SETTING),
        window_seconds=POST_WINDOW_SECONDS,
    )


def record_post(user: Actor) -> None:
    """Count one thread or reply against the member's hourly allowance."""
    if is_signed_in(user) and not is_moderator(user):
        _post_limit().record(str(getattr(user, "pk", "")))


def posting_block_reason(
    user: Actor, thread: Thread | None = None, category: Category | None = None
) -> str | None:
    """Return why ``user`` cannot post now, or ``None`` when they can.

    Pass ``thread`` for a reply, or ``category`` for a new thread. Checks, in
    order: signed in, the category allows it, the thread is not locked or
    hidden, the account is old enough, and the hourly limit is not used up.
    Staff skip the category, age and rate guards (but not the lock: they
    unlock a thread first).
    """
    if not is_signed_in(user):
        return NOT_SIGNED_IN_MESSAGE
    if thread is not None:
        category = thread.category
    if category is not None:
        reason = category_block_reason(user, category)
        if reason is not None:
            return reason
    if thread is not None:
        if not can_view_thread(user, thread):
            return "That thread is not available."
        if thread.is_locked:
            return LOCKED_MESSAGE
    if is_moderator(user):
        return None
    minimum = runtime_settings.get_int(MIN_AGE_SETTING)
    joined = getattr(user, "date_joined", None)
    if minimum and joined is not None:
        ready_at = joined + timedelta(minutes=minimum)
        if timezone.now() < ready_at:
            wait = max(1, int((ready_at - timezone.now()).total_seconds() // 60) + 1)
            return (
                f"New accounts must wait {minimum} minutes before posting. "
                f"Try again in about {wait} minute{'s' if wait != 1 else ''}."
            )
    if _post_limit().is_blocked(str(getattr(user, "pk", ""))):
        logger.warning(
            "Forum post refused, rate limit: user=%s", getattr(user, "pk", "")
        )
        return "You are posting too fast. Wait a while and try again."
    return None
