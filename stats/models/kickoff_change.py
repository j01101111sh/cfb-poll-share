"""An append-only record of a game's kickoff moving."""

from typing import override

from django.db import models
from django.utils import timezone

from stats.models.game import Game
from stats.models.sync_run import SyncRun


class KickoffChange(models.Model):
    """One change to a game's kickoff time or its "time to be determined" flag.

    Rows are only ever added. The lock scheduler reads them to re-time locks.
    """

    game = models.ForeignKey(
        Game, on_delete=models.PROTECT, related_name="kickoff_changes"
    )
    changed_at = models.DateTimeField(default=timezone.now)
    previous_start_date = models.DateTimeField(null=True, blank=True)
    new_start_date = models.DateTimeField(null=True, blank=True)
    previous_start_time_tbd = models.BooleanField()
    new_start_time_tbd = models.BooleanField()
    sync_run = models.ForeignKey(
        SyncRun, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        """Model options."""

        ordering = ("game_id", "changed_at")
        constraints = (
            models.UniqueConstraint(
                fields=["game", "changed_at"], name="unique_kickoff_change"
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the game and the new kickoff."""
        return f"{self.game_id}: {self.previous_start_date} -> {self.new_start_date}"
