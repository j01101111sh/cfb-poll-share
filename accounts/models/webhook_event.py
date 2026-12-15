"""The events a webhook endpoint can be told about."""

from django.db import models


class WebhookEvent(models.TextChoices):
    """What staff can subscribe an endpoint to.

    The first four share their values with the staff-only notification kinds,
    so ``notify_staff`` reaches webhooks without any emitter changing. The
    recaps are sent by scheduled jobs and have no inbox counterpart.
    """

    QUOTA_WARNING = "quota_warning", "CFBD quota warning"
    SYNC_FAILED = "sync_failed", "Data sync failed"
    SYNC_COMPLETED = "sync_completed", "Data sync finished"
    STALE_TASKS = "stale_tasks", "Worker tasks marked failed"
    LOCK_RECAP = "lock_recap", "Saturday lock recap"
    GRADING_RECAP = "grading_recap", "Sunday grading recap"
