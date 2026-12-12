"""A member's report of a post for staff to review."""

from typing import override

from django.conf import settings
from django.db import models

from forum.models.post import Post

MAX_DETAILS_LENGTH = 300


class ReportReason(models.TextChoices):
    """Why a post was reported."""

    SPAM = "spam", "Spam or advertising"
    ABUSE = "abuse", "Abusive or harassing"
    OFF_TOPIC = "off_topic", "Off topic"
    OTHER = "other", "Something else"


class PostReport(models.Model):
    """One member's report of one post.

    A member can report a post once; reporting again updates the same row.
    ``resolved_at`` is set when staff act on the post or dismiss the report.
    """

    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name="reports")
    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="forum_reports",
    )
    reason = models.CharField(max_length=20, choices=ReportReason)
    details = models.CharField(max_length=MAX_DETAILS_LENGTH, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True, db_index=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )

    class Meta:
        """Oldest first, and one report per member and post."""

        ordering = ("created_at", "id")
        constraints = (
            models.UniqueConstraint(
                fields=("post", "reporter"), name="forum_report_one_per_member"
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the reason."""
        return f"{self.get_reason_display()} (post {self.post_id})"
