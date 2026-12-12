"""A member's named leaderboard preset."""

from typing import override

from django.conf import settings
from django.db import models

from stats.models.leaderboard_column_preference import LeaderboardBoard


class SavedLeaderboardView(models.Model):
    """A bookmark of one leaderboard's filters and columns, kept by name.

    ``category`` is the stat tab, ``filters`` the board's other settings
    (season, conference, sort and so on) and ``columns`` the ordered stat keys
    shown. Unknown keys are ignored when the view is opened, so a renamed stat
    or tab never breaks a bookmark.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="saved_leaderboard_views",
    )
    name = models.CharField(max_length=60)
    board = models.CharField(max_length=10, choices=list(LeaderboardBoard.choices))
    category = models.CharField(max_length=40)
    filters = models.JSONField(default=dict, blank=True)
    columns = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        """Model options."""

        ordering = ("name", "pk")
        constraints = (
            models.UniqueConstraint(
                fields=["user", "name"], name="unique_saved_leaderboard_view_name"
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the name and owner."""
        return f"{self.name} ({self.user_id})"
