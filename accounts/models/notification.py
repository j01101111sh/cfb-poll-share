"""One in-app notification for one member."""

from typing import override

from django.conf import settings
from django.db import models

from accounts.models.notification_kind import STAFF_ONLY_KINDS, NotificationKind


class Notification(models.Model):
    """Something a member should know about, shown in their inbox.

    The body and title are plain text. ``link`` is a path on this site, never a
    full URL. ``dedupe_key`` lets an emitter say "this member was already told
    about this" so a recurring condition produces one notification.
    """

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications",
    )
    kind = models.CharField(max_length=32, choices=NotificationKind.choices)
    title = models.CharField(max_length=200)
    body = models.TextField(blank=True)
    link = models.CharField(max_length=200, blank=True)
    dedupe_key = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        """Newest first; one notification per dedupe key per member."""

        ordering = ("-created_at", "-pk")
        indexes = [  # noqa: RUF012  # Django's own Meta pattern
            models.Index(
                fields=["recipient", "read_at", "-created_at"],
                name="notification_inbox_idx",
            ),
        ]
        constraints = [  # noqa: RUF012  # Django's own Meta pattern
            models.UniqueConstraint(
                fields=["recipient", "dedupe_key"],
                condition=~models.Q(dedupe_key=""),
                name="notification_unique_dedupe_key",
            ),
        ]

    @override
    def __str__(self) -> str:
        """Describe the notification by kind and recipient id only."""
        return f"{self.kind} for user {self.recipient_id}"

    @property
    def is_staff_alert(self) -> bool:
        """Whether this is an operational alert rather than member activity."""
        return self.kind in STAFF_ONLY_KINDS
