"""Staff actions on threads and posts.

Each function checks that the actor is staff, so a view cannot forget to. Hiding
keeps the row (members see a "removed" note and staff can restore it); deleting
removes it for good. Every action is logged with who did it.
"""

import logging

from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from accounts.models import User
from forum.models import Post, Thread
from forum.services import access

logger = logging.getLogger(__name__)


class CannotDeleteOpeningPostError(Exception):
    """The opening post cannot go alone; delete the whole thread instead."""


def set_thread_locked(actor: User, thread: Thread, *, locked: bool) -> None:
    """Lock or unlock replies on ``thread``."""
    access.require_moderator(actor)
    Thread.objects.filter(pk=thread.pk).update(is_locked=locked)
    thread.is_locked = locked
    logger.info(
        "Forum thread %s: thread=%s by=%s", _verb(locked, "locked"), thread.pk, actor.pk
    )


def set_thread_hidden(actor: User, thread: Thread, *, hidden: bool) -> None:
    """Hide or restore ``thread`` for everyone but staff."""
    access.require_moderator(actor)
    Thread.objects.filter(pk=thread.pk).update(is_hidden=hidden)
    thread.is_hidden = hidden
    logger.info(
        "Forum thread %s: thread=%s by=%s", _verb(hidden, "hidden"), thread.pk, actor.pk
    )


def delete_thread(actor: User, thread: Thread) -> None:
    """Delete ``thread``, its posts and their reports."""
    access.require_moderator(actor)
    logger.info("Forum thread deleted: thread=%s by=%s", thread.pk, actor.pk)
    thread.delete()


def set_post_hidden(actor: User, post: Post, *, hidden: bool) -> None:
    """Hide or restore one post.

    Hiding settles the post's open reports, since staff have acted on it.
    """
    access.require_moderator(actor)
    with transaction.atomic():
        Post.objects.filter(pk=post.pk).update(is_hidden=hidden)
        post.is_hidden = hidden
        if hidden:
            post.reports.filter(resolved_at__isnull=True).update(
                resolved_at=timezone.now(), resolved_by=actor
            )
    logger.info(
        "Forum post %s: post=%s by=%s", _verb(hidden, "hidden"), post.pk, actor.pk
    )


def delete_post(actor: User, post: Post) -> None:
    """Delete one reply.

    Raises:
        CannotDeleteOpeningPostError: If ``post`` opens its thread.
    """
    access.require_moderator(actor)
    thread = post.thread
    first_id = thread.posts.order_by("created_at", "id").values_list("pk", flat=True)[0]
    if post.pk == first_id:
        raise CannotDeleteOpeningPostError
    with transaction.atomic():
        post.delete()
        latest = thread.posts.aggregate(latest=Max("created_at"))["latest"]
        if latest is not None:
            Thread.objects.filter(pk=thread.pk).update(last_post_at=latest)
    logger.info("Forum post deleted: post=%s by=%s", post.pk, actor.pk)


def _verb(on: bool, word: str) -> str:
    """Return ``word`` or its undo ("unhidden", "unlocked") for a log line."""
    return word if on else f"un{word}"
