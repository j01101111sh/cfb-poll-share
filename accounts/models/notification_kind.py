"""The kinds of notification a member can receive."""

from django.db import models


class NotificationKind(models.TextChoices):
    """What happened. Each kind can be turned off per member."""

    FORUM_REPLY = "forum_reply", "Reply to your forum thread"
    MODEL_COMMENT = "model_comment", "Comment on your model"
    COMMENT_REPORT = "comment_report", "Report of a comment on your model"
    MODEL_GRADED = "model_graded", "Your model's games were graded"
    MISSED_LOCK = "missed_lock", "Your model missed a lock"
    FORUM_REPORT = "forum_report", "Forum post reported (staff)"
    QUOTA_WARNING = "quota_warning", "CFBD quota warning (staff)"
    SYNC_FAILED = "sync_failed", "Data sync failed (staff)"
    SYNC_COMPLETED = "sync_completed", "Data sync finished (staff)"
    STALE_TASKS = "stale_tasks", "Worker tasks marked failed (staff)"


# Kinds only staff are sent, and so only staff see in their preferences.
STAFF_ONLY_KINDS: frozenset[str] = frozenset(
    {
        NotificationKind.FORUM_REPORT,
        NotificationKind.QUOTA_WARNING,
        NotificationKind.SYNC_FAILED,
        NotificationKind.SYNC_COMPLETED,
        NotificationKind.STALE_TASKS,
    }
)
