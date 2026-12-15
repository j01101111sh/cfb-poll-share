"""Links from leaderboard rows to team and player profiles.

The team profile (E11-02), the player profile (E11-03) and the matchup
comparator (E11-04) are all routed. An unrouted name gives a None link, so
rows and pages show plain text until the page exists. A page only has to
register its name:

- ``stats:team-profile`` (a ``Team``, kwarg ``pk``)
- ``stats:player-profile`` (a ``Player``, kwarg ``pk``)
- ``stats:matchup``, which takes ``?team=<Team pk>`` to pre-fill one side
"""

import logging
from dataclasses import dataclass

from django.urls import NoReverseMatch, reverse
from django.utils.html import format_html
from django.utils.http import urlencode
from django.utils.safestring import SafeString

from core.services import features
from stats.models import PlayerSeason, TeamSeason

logger = logging.getLogger(__name__)

TEAM_PROFILE = "stats:team-profile"
PLAYER_PROFILE = "stats:player-profile"
MATCHUP = "stats:matchup"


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


def player_url(player_id: int) -> str | None:
    """Return the profile URL of a ``Player``, or None while it is not available.

    The page is missing until it is routed and while player stats are off.
    """
    if not features.is_enabled("player_stats"):
        return None
    return _url(PLAYER_PROFILE, player_id)


def matchup_url(team_id: int) -> str | None:
    """Return the comparator URL with ``team_id`` pre-filled, or None until it exists."""
    try:
        base = reverse(MATCHUP)
    except NoReverseMatch:
        return None
    return f"{base}?{urlencode({'team': team_id})}"


def player_season_links(player_season_ids: list[int]) -> dict[int, RowLinks]:
    """Return profile links by ``PlayerSeason`` id, skipping the query if unrouted.

    One query covers every row, however many there are.
    """
    if player_url(0) is None and _url(TEAM_PROFILE, 0) is None:
        logger.debug("No profile routes yet; leaderboard rows are not linked")
        return {}
    rows = PlayerSeason.objects.filter(pk__in=player_season_ids).values_list(
        "pk", "player_id", "team_season__team_id"
    )
    return {
        pk: RowLinks(player=player_url(player_id), team=_url(TEAM_PROFILE, team_id))
        for pk, player_id, team_id in rows
    }


def name_cell(name: str, url: str | None) -> str | SafeString:
    """Return ``name``, as a link when the profile page exists.

    ``hx-boost="false"`` keeps the link a plain navigation: the leaderboard
    region boosts its links as swaps, and a swap request to a profile would get
    only the profile's trend fragment back, put inside the leaderboard.
    """
    if url is None:
        return name
    return format_html('<a href="{}" class="link" hx-boost="false">{}</a>', url, name)


def team_season_urls(team_season_ids: list[int]) -> dict[int, str]:
    """Return team profile URLs by ``TeamSeason`` id; one query, none if unrouted."""
    if _url(TEAM_PROFILE, 0) is None:
        return {}
    rows = TeamSeason.objects.filter(pk__in=team_season_ids).values_list(
        "pk", "team_id"
    )
    return {pk: reverse(TEAM_PROFILE, kwargs={"pk": team_id}) for pk, team_id in rows}
