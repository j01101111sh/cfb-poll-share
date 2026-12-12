"""One member's ballot as it stood when a Group Poll was built."""

from typing import TYPE_CHECKING, override

from django.conf import settings
from django.db import models

from rankings.models.group_poll_release import GroupPollRelease

if TYPE_CHECKING:
    from django.db.models.manager import RelatedManager

    from rankings.models.group_poll_pick import GroupPollPick


class GroupPollBallot(models.Model):
    """A voter's top 25 for one release, with the names kept as text.

    The voter and ranking titles are copied so the page still reads if the
    account or ranking is later deleted. A ballot with no picks is not stored.
    """

    release = models.ForeignKey(
        GroupPollRelease, on_delete=models.CASCADE, related_name="ballots"
    )
    voter = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="group_poll_ballots",
    )
    voter_name = models.CharField(max_length=150)
    ranking_title = models.CharField(max_length=120)

    picks: RelatedManager[GroupPollPick]

    class Meta:
        """Ordering."""

        ordering = ("release", "voter_name", "id")

    @override
    def __str__(self) -> str:
        """Return the voter's name and release."""
        return f"{self.voter_name} in {self.release}"
