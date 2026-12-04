"""A weekly ranking (AP, Coaches or CFP), pinned to when it was known."""

from typing import override

from django.db import models
from django.utils import timezone

from stats.models.game import SeasonType
from stats.models.season import Season


class PollType(models.TextChoices):
    """The rankings we store."""

    AP = "ap", "AP Top 25"
    COACHES = "coaches", "Coaches Poll"
    CFP = "cfp", "College Football Playoff"


class Poll(models.Model):
    """One poll for one week.

    CFBD gives no release time, so ADR 0005 pins each poll two ways.
    ``first_seen_at`` is when our sync first stored it and is the only honest
    "known at" value for live picks; the sync never changes it.
    ``available_from`` is the earliest kickoff of any game in the same season,
    season type and week, an upper bound used only when backfilling history.
    It is null when no game of that week is stored.
    """

    season = models.ForeignKey(Season, on_delete=models.PROTECT, related_name="polls")
    season_type = models.CharField(max_length=20, choices=list(SeasonType.choices))
    week = models.PositiveSmallIntegerField()
    poll_type = models.CharField(max_length=20, choices=list(PollType.choices))
    first_seen_at = models.DateTimeField(default=timezone.now)
    available_from = models.DateTimeField(null=True, blank=True)

    class Meta:
        """Model options."""

        ordering = ("-season_id", "season_type", "week", "poll_type")
        constraints = (
            models.UniqueConstraint(
                fields=["season", "season_type", "week", "poll_type"],
                name="unique_poll",
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the poll type, season and week."""
        return f"{self.get_poll_type_display()} {self.season_id} {self.season_type} week {self.week}"
