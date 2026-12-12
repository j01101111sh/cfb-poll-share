"""A forum thread: a titled conversation in one category."""

import secrets
from typing import TYPE_CHECKING, override

from django.conf import settings
from django.db import models

from forum.models.category import Category

if TYPE_CHECKING:
    from django.db.models.manager import RelatedManager

    from forum.models.post import Post

MAX_TITLE_LENGTH = 120


def new_thread_slug() -> str:
    """Return an unguessable slug for a thread link."""
    return secrets.token_urlsafe(9)


class Thread(models.Model):
    """A conversation, optionally about one ranking, team or game.

    The opening message is the thread's first ``Post``. A deleted author or
    linked object never removes the thread: ``author`` and the links use
    ``SET_NULL`` so history survives (see ``accounts.services.member_names``).
    """

    category = models.ForeignKey(
        Category, on_delete=models.PROTECT, related_name="threads"
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="forum_threads",
    )
    title = models.CharField(max_length=MAX_TITLE_LENGTH)
    slug = models.SlugField(
        max_length=16, unique=True, default=new_thread_slug, editable=False
    )
    created_at = models.DateTimeField(auto_now_add=True)
    # Newest activity first in the category list; bumped by every visible reply.
    last_post_at = models.DateTimeField(db_index=True)
    is_locked = models.BooleanField(
        default=False, help_text="Nobody can reply while a thread is locked."
    )
    is_hidden = models.BooleanField(
        default=False, help_text="Hidden threads are only shown to staff."
    )
    ranking = models.ForeignKey(
        "rankings.RankingConfig",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="forum_threads",
    )
    team = models.ForeignKey(
        "stats.Team",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="forum_threads",
    )
    game = models.ForeignKey(
        "stats.Game",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="forum_threads",
    )

    # Reverse side of ``Post.thread``, declared so the type checker knows it.
    posts: RelatedManager[Post]

    class Meta:
        """Newest activity first."""

        ordering = ("-last_post_at", "-id")

    @override
    def __str__(self) -> str:
        """Return the title."""
        return self.title
