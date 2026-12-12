"""One message in a forum thread."""

from typing import TYPE_CHECKING, override

from django.conf import settings
from django.db import models

from forum.models.thread import Thread

if TYPE_CHECKING:
    from django.db.models.manager import RelatedManager

    from forum.models.post_report import PostReport
    from forum.models.post_revision import PostRevision

MAX_BODY_LENGTH = 10_000


class Post(models.Model):
    """A Markdown message. The first post of a thread is its opening message."""

    thread = models.ForeignKey(Thread, on_delete=models.CASCADE, related_name="posts")
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="forum_posts",
    )
    body = models.TextField(max_length=MAX_BODY_LENGTH)
    created_at = models.DateTimeField(auto_now_add=True)
    is_hidden = models.BooleanField(
        default=False,
        help_text="A hidden post shows as removed to members; staff still see it.",
    )

    edited_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When the author last changed the body; empty if never edited.",
    )

    # Reverse sides of ``PostReport.post`` and ``PostRevision.post``, declared so
    # the type checker knows them.
    reports: RelatedManager[PostReport]
    revisions: RelatedManager[PostRevision]

    class Meta:
        """Oldest first, so a thread reads top to bottom."""

        ordering = ("created_at", "id")

    @override
    def __str__(self) -> str:
        """Return the start of the body."""
        return self.body[:60]
