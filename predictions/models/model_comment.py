"""A member's comment on a predictive model, kept apart from the model itself."""

from typing import override

from django.conf import settings
from django.db import models

from predictions.models.predictive_model import PredictiveModel

# Longest comment accepted, in characters.
MAX_COMMENT_LENGTH = 2000


class ModelComment(models.Model):
    """One comment, or a reply to one, on a model's page.

    Comments are never part of the model: a locked model stays immutable and
    nothing here feeds a pick, so the no-lookahead rule is unaffected. A reply
    points at a top-level comment (``parent``); replies do not nest further.
    ``hidden_at`` removes a comment from everyone but moderators without
    deleting it. The author is kept null if their account is deleted.
    """

    model = models.ForeignKey(
        PredictiveModel, on_delete=models.CASCADE, related_name="comments"
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    parent = models.ForeignKey(
        "self",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="replies",
    )
    body = models.TextField(max_length=MAX_COMMENT_LENGTH)
    created_at = models.DateTimeField(auto_now_add=True)
    hidden_at = models.DateTimeField(null=True, blank=True)
    hidden_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )

    class Meta:
        """Oldest first, so a thread reads top to bottom."""

        ordering = ("created_at", "id")
        indexes = (models.Index(fields=("model", "created_at"), name="comment_model"),)

    @override
    def __str__(self) -> str:
        """Return the model and comment id."""
        return f"comment {self.pk} on model {self.model_id}"
