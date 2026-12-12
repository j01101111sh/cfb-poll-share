"""A member's choice to receive, or not receive, one kind of notification."""

from typing import override

from django.conf import settings
from django.db import models

from accounts.models.notification_kind import NotificationKind


class NotificationPreference(models.Model):
    """An override of the default (on) for one kind. No row means on."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notification_preferences",
    )
    kind = models.CharField(max_length=32, choices=NotificationKind.choices)
    enabled = models.BooleanField(default=True)

    class Meta:
        """One row per member and kind."""

        constraints = [  # noqa: RUF012  # Django's own Meta pattern
            models.UniqueConstraint(
                fields=["user", "kind"], name="notification_preference_unique"
            ),
        ]

    @override
    def __str__(self) -> str:
        """Describe the preference by ids and kind only."""
        return f"{self.kind}={self.enabled} for user {self.user_id}"
