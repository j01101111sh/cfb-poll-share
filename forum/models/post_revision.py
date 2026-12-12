"""An earlier version of a forum post, kept when its author edits it."""

from typing import override

from django.db import models

from forum.models.post import MAX_BODY_LENGTH, Post


class PostRevision(models.Model):
    """The body a post had before one edit, so staff can see what changed."""

    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name="revisions")
    body = models.TextField(max_length=MAX_BODY_LENGTH)
    saved_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        """Oldest version first."""

        ordering = ("saved_at", "id")

    @override
    def __str__(self) -> str:
        """Return the start of the old body."""
        return self.body[:60]
