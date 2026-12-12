"""One team's line in a Group Poll."""

from typing import override

from django.db import models

from rankings.models.group_poll_release import GroupPollRelease


class GroupPollEntry(models.Model):
    """A team that got votes, with its points and movement.

    Teams ranked 1 to 25 are the poll; later ones are "also receiving votes".
    ``previous_rank`` is the place in the release before this one, and null for
    a team that was not in that poll's top 25 (shown as NEW).
    """

    release = models.ForeignKey(
        GroupPollRelease, on_delete=models.CASCADE, related_name="entries"
    )
    team_season = models.ForeignKey(
        "stats.TeamSeason", on_delete=models.PROTECT, related_name="group_poll_entries"
    )
    rank = models.PositiveSmallIntegerField()
    points = models.PositiveIntegerField()
    first_place_votes = models.PositiveSmallIntegerField(default=0)
    voters = models.PositiveSmallIntegerField()
    high = models.PositiveSmallIntegerField()
    low = models.PositiveSmallIntegerField()
    previous_rank = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        """A team and a rank appear once per release."""

        ordering = ("release", "rank")
        constraints = (
            models.UniqueConstraint(
                fields=("release", "rank"), name="group_poll_entry_unique_rank"
            ),
            models.UniqueConstraint(
                fields=("release", "team_season"), name="group_poll_entry_unique_team"
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the rank and team season."""
        return f"#{self.rank} team season {self.team_season_id}"
