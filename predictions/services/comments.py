"""Comments on a predictive model: who may do what, and the actions themselves.

Comments live beside a model and never touch it, so locking is unaffected.
Any signed-in member who can open the model may comment while the owner has
comments on. The owner moderates comments on their own model and staff may
moderate any (Josh's rule for models: only the owner changes the model, but
comments are the community's).
"""

import logging
from dataclasses import dataclass
from typing import cast

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Count
from django.urls import reverse
from django.utils import timezone

from accounts.models import NotificationKind, User
from accounts.services.notifications import notify
from accounts.services.rate_limit import FailureLimit
from predictions.models import (
    MAX_COMMENT_LENGTH,
    ModelComment,
    ModelCommentReport,
    PredictiveModel,
)
from predictions.services.access import can_edit_model, can_view_model
from rankings.services.access import Actor, is_staff

logger = logging.getLogger(__name__)

# A member may post this many comments in a window (a fixed window, per user).
COMMENT_LIMIT = FailureLimit(scope="model-comment", max_failures=10, window_seconds=600)


def can_comment(user: Actor, model: PredictiveModel) -> bool:
    """Return whether ``user`` may post on ``model`` right now."""
    return model.comments_enabled and can_view_model(user, model)


def can_moderate(user: Actor, model: PredictiveModel) -> bool:
    """Return whether ``user`` is the model's owner or staff."""
    return can_edit_model(user, model) or is_staff(user)


def post_comment(
    user: Actor, model: PredictiveModel, body: str, parent_id: int | None = None
) -> ModelComment:
    """Add a comment (or a reply) by ``user`` to ``model``.

    Raises ``PermissionDenied`` if ``user`` may not comment and
    ``ValidationError`` for a blank or long body, a bad parent, or a rate limit.
    """
    if not can_comment(user, model):
        raise PermissionDenied
    text = body.strip()
    if not text:
        raise ValidationError("Write something before posting.")
    if len(text) > MAX_COMMENT_LENGTH:
        raise ValidationError(f"Keep comments under {MAX_COMMENT_LENGTH} characters.")
    parent = None
    if parent_id is not None:
        parent = ModelComment.objects.filter(
            pk=parent_id, model=model, parent__isnull=True, hidden_at__isnull=True
        ).first()
        if parent is None:
            raise ValidationError("That comment is not there to reply to.")
    subject = str(getattr(user, "pk"))  # noqa: B009  # actor is a signed-in user
    if COMMENT_LIMIT.is_blocked(subject):
        logger.warning("Comment refused, rate limit reached: user=%s", subject)
        raise ValidationError("You are posting too fast. Wait a few minutes.")
    COMMENT_LIMIT.record(subject)
    comment = ModelComment.objects.create(
        model=model, author=cast(User, user), parent=parent, body=text
    )
    _notify_of_comment(comment)
    return comment


def _notify_of_comment(comment: ModelComment) -> None:
    """Tell the model's owner, and the author being replied to, about a comment."""
    model = comment.model
    link = reverse("predictions:model", args=[model.slug]) + "?tab=activity#comments"
    who = comment.author.public_name if comment.author else "A member"
    recipients: list[User] = []
    if model.owner is not None:
        recipients.append(model.owner)
    if comment.parent is not None and comment.parent.author is not None:
        recipients.append(comment.parent.author)
    seen: set[int] = set()
    for recipient in recipients:
        if recipient.pk in seen or (
            comment.author and recipient.pk == comment.author.pk
        ):
            continue
        seen.add(recipient.pk)
        # A reply's author may have lost access to a model made private since.
        if not can_view_model(recipient, model):
            continue
        notify(
            recipient,
            NotificationKind.MODEL_COMMENT,
            title=f"{who} commented on {model.name}",
            body=comment.body[:200],
            link=link,
        )


@dataclass(frozen=True, slots=True)
class CommentThread:
    """A top-level comment with its replies, oldest first."""

    comment: ModelComment
    replies: list[ModelComment]


def visible_comments(user: Actor, model: PredictiveModel) -> list[CommentThread]:
    """Return the comment threads ``user`` may see on ``model``.

    Hidden comments, and replies under them, show only to moderators.
    Each comment carries ``report_count`` (shown to moderators only).
    """
    queryset = (
        ModelComment.objects.filter(model=model)
        .select_related("author")
        .annotate(report_count=Count("reports"))
    )
    if not can_moderate(user, model):
        queryset = queryset.filter(hidden_at__isnull=True)
    rows = list(queryset)
    threads = {row.pk: CommentThread(row, []) for row in rows if row.parent_id is None}
    for row in rows:
        if row.parent_id in threads:
            threads[row.parent_id].replies.append(row)
    return list(threads.values())


def set_hidden(user: Actor, comment: ModelComment, hidden: bool) -> None:
    """Hide or unhide ``comment``; owner or staff only."""
    if not can_moderate(user, comment.model):
        raise PermissionDenied
    comment.hidden_at = timezone.now() if hidden else None
    comment.hidden_by = cast(User, user) if hidden else None
    comment.save(update_fields=["hidden_at", "hidden_by"])


def delete_comment(user: Actor, comment: ModelComment) -> None:
    """Delete ``comment`` and its replies; owner or staff only."""
    if not can_moderate(user, comment.model):
        raise PermissionDenied
    comment.delete()


def report_comment(user: Actor, comment: ModelComment) -> bool:
    """Record ``user``'s report of ``comment``; return False if already made."""
    if not can_view_model(user, comment.model):
        raise PermissionDenied
    try:
        with transaction.atomic():
            ModelCommentReport.objects.create(
                comment=comment, reporter=cast(User, user)
            )
    except IntegrityError:
        return False
    owner = comment.model.owner
    if owner is not None and owner.pk != getattr(user, "pk", None):
        notify(
            owner,
            NotificationKind.COMMENT_REPORT,
            title=f"A comment on {comment.model.name} was reported",
            body=comment.body[:200],
            link=reverse("predictions:model", args=[comment.model.slug])
            + "?tab=activity#comments",
        )
    return True


def set_comments_enabled(user: Actor, model: PredictiveModel, enabled: bool) -> None:
    """Turn comments on or off for ``model``; owner only (existing ones stay)."""
    if not can_edit_model(user, model):
        raise PermissionDenied
    model.comments_enabled = enabled
    model.save(update_fields=["comments_enabled"])
