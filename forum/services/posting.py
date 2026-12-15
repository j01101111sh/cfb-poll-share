"""Start threads and post replies."""

import logging
from dataclasses import dataclass

from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from accounts.models import NotificationKind, User
from accounts.services.notifications import notify
from forum.models import Category, Post, Thread
from forum.services import access

logger = logging.getLogger(__name__)


class PostingNotAllowedError(Exception):
    """The member may not post right now; the message is safe to show them."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ThreadLinks:
    """What a new thread is about. Each is optional."""

    ranking_id: int | None = None
    team_id: int | None = None
    game_id: int | None = None


def create_thread(
    user: User,
    category: Category,
    *,
    title: str,
    body: str,
    links: ThreadLinks | None = None,
) -> Thread:
    """Create a thread and its opening post.

    Raises:
        PostingNotAllowedError: If ``user`` is signed out, too new, over the limit, or the
            category does not let them post.
    """
    reason = access.posting_block_reason(user, category=category)
    if reason is not None:
        raise PostingNotAllowedError(reason)
    links = links or ThreadLinks()
    now = timezone.now()
    with transaction.atomic():
        thread = Thread.objects.create(
            category=category,
            author=user,
            title=title.strip(),
            last_post_at=now,
            ranking_id=links.ranking_id,
            team_id=links.team_id,
            game_id=links.game_id,
        )
        Post.objects.create(thread=thread, author=user, body=body.strip())
    access.record_post(user)
    logger.info("Forum thread created: thread=%s user=%s", thread.pk, user.pk)
    return thread


def create_reply(user: User, thread: Thread, *, body: str) -> Post:
    """Add a reply to ``thread`` and bump its activity time.

    Raises:
        PostingNotAllowedError: If the thread is locked or hidden, or ``user`` is
            signed out, too new or over the limit.
    """
    reason = access.posting_block_reason(user, thread)
    if reason is not None:
        raise PostingNotAllowedError(reason)
    with transaction.atomic():
        post = Post.objects.create(thread=thread, author=user, body=body.strip())
        Thread.objects.filter(pk=thread.pk).update(last_post_at=post.created_at)
    access.record_post(user)
    logger.info("Forum reply created: post=%s user=%s", post.pk, user.pk)
    _notify_thread_author(user, thread, post)
    return post


def _notify_thread_author(user: User, thread: Thread, post: Post) -> None:
    """Tell the thread's author about a reply from someone else."""
    if thread.author is None or thread.author.pk == user.pk:
        return
    if not access.can_view_thread(thread.author, thread):
        return  # e.g. the category became staff-only; the link would 404
    notify(
        thread.author,
        NotificationKind.FORUM_REPLY,
        title=f'{user.public_name} replied to "{thread.title}"',
        body=post.body[:200],
        link=f"{reverse('forum:thread', args=[thread.slug])}#post-{post.pk}",
    )
