"""One weekly Group Poll, frozen when it was built."""

from typing import TYPE_CHECKING, override

from django.db import models

from stats.models import SeasonType

if TYPE_CHECKING:
    from django.db.models.manager import RelatedManager

    from rankings.models.group_poll_ballot import GroupPollBallot
    from rankings.models.group_poll_entry import GroupPollEntry


class GroupPollRelease(models.Model):
    """The Group Poll for one season and poll week.

    Built once and never changed: its ballots, picks and entries are copies, so a
    member who edits or deletes a ranking, or whose account goes away, does not
    alter a past poll.
    """

    season = models.ForeignKey(
        "stats.Season", on_delete=models.CASCADE, related_name="group_polls"
    )
    season_type = models.CharField(max_length=12, choices=list(SeasonType.choices))
    week = models.PositiveSmallIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    ballots: RelatedManager[GroupPollBallot]
    entries: RelatedManager[GroupPollEntry]

    class Meta:
        """One release per week."""

        ordering = ("season", "season_type", "week")
        constraints = (
            models.UniqueConstraint(
                fields=("season", "season_type", "week"),
                name="group_poll_one_per_week",
            ),
        )

    @override
    def __str__(self) -> str:
        """Return the season and week key."""
        return f"Group poll {self.season_id} {self.key}"

    @property
    def key(self) -> str:
        """Return the poll week key, such as ``regular-5``."""
        return f"{self.season_type}-{self.week}"
