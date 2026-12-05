"""Links from leaderboard rows to team and player profiles.

The profile pages arrive with E11-02 and E11-03. Until then the routes below do
not exist and every link is None, so rows show plain text. A profile page only
has to register these names, each taking the model's primary key as ``pk``:

- ``stats:team-profile`` (a ``Team``)
- ``stats:player-profile`` (a ``Player``)
"""

import logging
from dataclasses import dataclass

from django.urls import NoReverseMatch, reverse

from stats.models import PlayerSeason

logger = logging.getLogger(__name__)

TEAM_PROFILE = "stats:team-profile"
PLAYER_PROFILE = "stats:player-profile"


@dataclass(frozen=True, slots=True, kw_only=True)
class RowLinks:
    """Profile URLs for one player-season row; None where no page exists."""

    player: str | None
    team: str | None


def _url(name: str, pk: int) -> str | None:
    """Return the URL of route ``name`` for ``pk``, or None if it is not routed."""
    try:
        return reverse(name, kwargs={"pk": pk})
    except NoReverseMatch:
        return None


def player_season_links(player_season_ids: list[int]) -> dict[int, RowLinks]:
    """Return profile links by ``PlayerSeason`` id, skipping the query if unrouted.

    One query covers every row, however many there are.
    """
    if _url(PLAYER_PROFILE, 0) is None and _url(TEAM_PROFILE, 0) is None:
        logger.debug("No profile routes yet; leaderboard rows are not linked")
        return {}
    rows = PlayerSeason.objects.filter(pk__in=player_season_ids).values_list(
        "pk", "player_id", "team_season__team_id"
    )
    return {
        pk: RowLinks(
            player=_url(PLAYER_PROFILE, player_id), team=_url(TEAM_PROFILE, team_id)
        )
        for pk, player_id, team_id in rows
    }
