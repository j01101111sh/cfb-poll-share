"""Let an author edit their own post, keeping the earlier text for staff."""

import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from accounts.models import User
from core.services import runtime_settings
from forum.models import Post, PostRevision
from forum.services import access

logger = logging.getLogger(__name__)

EDIT_WINDOW_SETTING = "FORUM_EDIT_WINDOW_MINUTES"


class EditNotAllowedError(Exception):
    """The member may not edit this post; the message is safe to show them."""


def edit_block_reason(user: access.Actor, post: Post) -> str | None:
    """Return why ``user`` cannot edit ``post`` now, or ``None`` when they can.

    Only the author may edit, never staff. A hidden post, a locked or hidden
    thread, and a post older than the edit window are all closed to editing.
    """
    if not access.is_signed_in(user) or post.author_id != getattr(user, "pk", None):
        return "You can only edit your own posts."
    if not access.can_view_thread(user, post.thread):
        return "That thread is not available."
    if post.thread.is_locked:
        return access.LOCKED_MESSAGE
    category_reason = access.category_block_reason(user, post.thread.category)
    if category_reason is not None:
        return category_reason
    if post.is_hidden:
        return "A post hidden by staff cannot be edited."
    minutes = runtime_settings.get_int(EDIT_WINDOW_SETTING)
    if minutes and timezone.now() > post.created_at + timedelta(minutes=minutes):
        return f"Posts can only be edited for {minutes} minutes after they are sent."
    return None


def edit_post(user: User, post: Post, *, body: str) -> Post:
    """Replace ``post``'s body and save the old one as a revision.

    A save that changes nothing is ignored, so it neither marks the post
    "edited" nor adds an empty revision.

    Raises:
        EditNotAllowedError: If ``user`` may not edit ``post`` right now.
    """
    reason = edit_block_reason(user, post)
    if reason is not None:
        raise EditNotAllowedError(reason)
    new_body = body.strip()
    if new_body == post.body:
        return post
    with transaction.atomic():
        PostRevision.objects.create(post=post, body=post.body)
        post.body = new_body
        post.edited_at = timezone.now()
        post.save(update_fields=["body", "edited_at"])
    logger.info("Forum post edited: post=%s user=%s", post.pk, user.pk)
    return post


def post_history(actor: access.Actor, post: Post) -> list[PostRevision]:
    """Return the earlier versions of ``post``, oldest first, for staff only."""
    access.require_moderator(actor)
    return list(post.revisions.all())
