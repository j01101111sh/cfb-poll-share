"""One team's place in a poll."""

from typing import override

from django.db import models

from stats.models.poll import Poll
from stats.models.team_season import TeamSeason


class PollEntry(models.Model):
    """A ranked team. Points and first-place votes are null where CFBD omits them."""

    poll = models.ForeignKey(Poll, on_delete=models.CASCADE, related_name="entries")
    team_season = models.ForeignKey(
        TeamSeason, on_delete=models.PROTECT, related_name="poll_entries"
    )
    rank = models.PositiveSmallIntegerField()
    points = models.IntegerField(null=True, blank=True)
    first_place_votes = models.IntegerField(null=True, blank=True)

    class Meta:
        """Model options."""

        verbose_name_plural = "poll entries"
        ordering = ("poll_id", "rank", "team_season_id")
        constraints = (
            models.UniqueConstraint(
                fields=["poll", "team_season"], name="unique_poll_entry"
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the rank and team."""
        return f"#{self.rank} {self.team_season.team}"
