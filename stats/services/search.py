"""Find teams and players by name with PostgreSQL trigram matching."""

import logging
from dataclasses import dataclass

from django.contrib.postgres.search import (
    TrigramWordSimilarity,  # ty: ignore[missing-module-member]  # stubs omit this Django 4.0+ function
)
from django.db.models import Q
from django.urls import NoReverseMatch, reverse
from django.utils.http import urlencode

from core.services import features
from stats.models.player import Player
from stats.models.player_season import PlayerSeason
from stats.models.team import Team
from stats.models.team_season import TeamSeason

logger = logging.getLogger(__name__)

# Shorter queries match too much to be useful; the box waits for two letters.
MIN_QUERY_LENGTH = 2
# Longest query we search for; anything beyond it cannot help a name match.
MAX_QUERY_LENGTH = 100
# Hits shown per kind in the live dropdown.
DEFAULT_LIMIT = 8
# Word similarity at or above this counts as a typo-tolerant match.
SIMILARITY_THRESHOLD = 0.4


def _profile_url(url_name: str, pk: int) -> str | None:
    """Return the profile page URL for ``pk``, or ``None`` until that page exists.

    The names match ``stats.services.profile_links``: E11 profile pages register
    ``stats:team-profile`` and ``stats:player-profile`` taking ``pk``.
    """
    try:
        return reverse(url_name, kwargs={"pk": pk})
    except NoReverseMatch:
        return None


def _leaderboard_url(url_name: str, **params: str | int) -> str:
    """Return a leaderboard link with ``params`` as its query string."""
    return f"{reverse(url_name)}?{urlencode(params)}"


@dataclass(frozen=True, slots=True, kw_only=True)
class TeamHit:
    """A team that matched the query, with its newest season for context."""

    team: Team
    latest: TeamSeason | None = None

    @property
    def url(self) -> str | None:
        """Return the team's profile, else its conference's team leaderboard.

        With no season on file there is nowhere useful to go, so no link.
        """
        profile = _profile_url("stats:team-profile", self.team.pk)
        if profile is not None or self.latest is None:
            return profile
        params: dict[str, str | int] = {
            "season": self.latest.season_id,
            "division": self.latest.classification,
        }
        if self.latest.conference_id is not None:
            params["conference"] = self.latest.conference_id
        return _leaderboard_url("stats:leaderboards", **params)


@dataclass(frozen=True, slots=True, kw_only=True)
class PlayerHit:
    """A player that matched, with the most recent roster row for context."""

    player: Player
    latest: PlayerSeason | None

    @property
    def url(self) -> str | None:
        """Return the player's profile, else the player leaderboard for their team.

        With no roster row on file there is nowhere useful to go, so no link.
        """
        profile = _profile_url("stats:player-profile", self.player.pk)
        if profile is not None or self.latest is None:
            return profile
        team_season = self.latest.team_season
        params: dict[str, str | int] = {
            "season": self.latest.season_id,
            "division": team_season.classification,
        }
        if team_season.conference_id is not None:
            params["conference"] = team_season.conference_id
        if self.latest.position:
            params["position"] = self.latest.position
        return _leaderboard_url("stats:player-leaderboards", **params)


@dataclass(frozen=True, slots=True, kw_only=True)
class SearchResults:
    """Everything a search found, grouped by kind."""

    query: str
    teams: tuple[TeamHit, ...]
    players: tuple[PlayerHit, ...]

    @property
    def is_empty(self) -> bool:
        """Return whether nothing matched."""
        return not self.teams and not self.players


def normalize_query(raw: str) -> str:
    """Trim and cap a raw query, collapsing runs of whitespace."""
    return " ".join(raw.split())[:MAX_QUERY_LENGTH]


def search_teams(query: str, limit: int = DEFAULT_LIMIT) -> tuple[TeamHit, ...]:
    """Return teams whose school or abbreviation matches ``query``, best first.

    A substring or exact abbreviation always matches; the trigram score also
    admits near-misses such as ``Alabma`` and orders everything.
    """
    rows = (
        Team.objects.annotate(score=TrigramWordSimilarity(query, "school"))
        .filter(
            Q(school__icontains=query)
            | Q(abbreviation__iexact=query)
            | Q(score__gte=SIMILARITY_THRESHOLD)
        )
        .order_by("-score", "school")[:limit]
    )
    teams = list(rows)
    # One query for every hit's newest season; the first per team wins.
    latest: dict[int, TeamSeason] = {}
    seasons = TeamSeason.objects.filter(team_id__in=[t.pk for t in teams])
    for row in seasons.order_by("-season_id"):
        latest.setdefault(row.team_id, row)
    return tuple(TeamHit(team=t, latest=latest.get(t.pk)) for t in teams)


def search_players(query: str, limit: int = DEFAULT_LIMIT) -> tuple[PlayerHit, ...]:
    """Return players whose name matches ``query``, best first.

    Always empty while player stats are off.
    """
    if not features.is_enabled("player_stats"):
        return ()
    players = list(
        Player.objects.annotate(score=TrigramWordSimilarity(query, "name"))
        .filter(Q(name__icontains=query) | Q(score__gte=SIMILARITY_THRESHOLD))
        .order_by("-score", "name")[:limit]
    )
    # One query for every hit's newest roster row; the first per player wins.
    latest: dict[int, PlayerSeason] = {}
    seasons = PlayerSeason.objects.filter(
        player_id__in=[p.pk for p in players]
    ).select_related("team_season__team", "season")
    for row in seasons.order_by("-season_id", "-pk"):
        latest.setdefault(row.player_id, row)
    return tuple(PlayerHit(player=p, latest=latest.get(p.pk)) for p in players)


def search(raw_query: str, limit: int = DEFAULT_LIMIT) -> SearchResults:
    """Search teams and players for ``raw_query``.

    A query shorter than ``MIN_QUERY_LENGTH`` returns no hits, without
    touching the database.
    """
    query = normalize_query(raw_query)
    if len(query) < MIN_QUERY_LENGTH:
        return SearchResults(query=query, teams=(), players=())
    results = SearchResults(
        query=query,
        teams=search_teams(query, limit),
        players=search_players(query, limit),
    )
    logger.debug(
        "Search found %d teams and %d players",
        len(results.teams),
        len(results.players),
    )
    return results
