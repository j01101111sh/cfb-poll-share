"""A member's report of a comment for staff and the model's owner to review."""

from typing import override

from django.conf import settings
from django.db import models

from predictions.models.model_comment import ModelComment


class ModelCommentReport(models.Model):
    """One member reporting one comment. A member reports a comment once."""

    comment = models.ForeignKey(
        ModelComment, on_delete=models.CASCADE, related_name="reports"
    )
    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        """One report per member and comment."""

        constraints = (
            models.UniqueConstraint(
                fields=("comment", "reporter"), name="comment_report_once"
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the comment id and reporter id."""
        return f"report of comment {self.comment_id} by user {self.reporter_id}"
