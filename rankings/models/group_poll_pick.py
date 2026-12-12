"""One team on a stored ballot."""

from typing import override

from django.db import models
from django.db.models import Q

from rankings.models.group_poll_ballot import GroupPollBallot

# AP-style: 25 for first place down to 1 for 25th.
BALLOT_SIZE = 25


class GroupPollPick(models.Model):
    """A team at a rank (1 to 25) on a stored ballot."""

    ballot = models.ForeignKey(
        GroupPollBallot, on_delete=models.CASCADE, related_name="picks"
    )
    team_season = models.ForeignKey(
        "stats.TeamSeason", on_delete=models.PROTECT, related_name="group_poll_picks"
    )
    rank = models.PositiveSmallIntegerField()

    class Meta:
        """A rank and a team appear once per ballot."""

        ordering = ("ballot", "rank")
        constraints = (
            models.UniqueConstraint(
                fields=("ballot", "rank"), name="group_poll_pick_unique_rank"
            ),
            models.UniqueConstraint(
                fields=("ballot", "team_season"), name="group_poll_pick_unique_team"
            ),
            models.CheckConstraint(
                condition=Q(rank__gte=1) & Q(rank__lte=BALLOT_SIZE),
                name="group_poll_pick_rank_range",
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the rank and team season."""
        return f"#{self.rank} team season {self.team_season_id}"
