"""A member's saved default columns for one leaderboard category."""

from typing import override

from django.conf import settings
from django.db import models


class LeaderboardBoard(models.TextChoices):
    """Which leaderboard a preference belongs to."""

    TEAM = "team", "Team"
    PLAYER = "player", "Player"


class LeaderboardColumnPreference(models.Model):
    """The stat keys a member shows in each row by default (E6-09).

    One row per member, board and category. ``columns`` is the ordered list the
    column picker saved; a ``cols`` in the URL always overrides it. Unknown keys
    are ignored when it is read, so a renamed stat never breaks a page.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="leaderboard_column_preferences",
    )
    board = models.CharField(max_length=10, choices=list(LeaderboardBoard.choices))
    category = models.CharField(max_length=40)
    columns = models.JSONField(default=list)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        """Model options."""

        constraints = (
            models.UniqueConstraint(
                fields=["user", "board", "category"],
                name="unique_leaderboard_column_preference",
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the board, category and user."""
        return f"{self.board}/{self.category} columns of {self.user_id}"
