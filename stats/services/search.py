"""Find teams and players by name with PostgreSQL trigram matching."""

import logging
from dataclasses import dataclass

# django-stubs omits this function (Django 4.0+), hence the suppression.
from django.contrib.postgres.search import (
    TrigramWordSimilarity,  # ty: ignore[missing-module-member]
)
from django.db.models import Q
from django.urls import NoReverseMatch, reverse

from stats.models.player import Player
from stats.models.player_season import PlayerSeason
from stats.models.team import Team

logger = logging.getLogger(__name__)

# Shorter queries match too much to be useful; the box waits for two letters.
MIN_QUERY_LENGTH = 2
# Longest query we search for; anything beyond it cannot help a name match.
MAX_QUERY_LENGTH = 100
# Hits shown per kind in the live dropdown.
DEFAULT_LIMIT = 8
# Word similarity at or above this counts as a typo-tolerant match.
SIMILARITY_THRESHOLD = 0.4


def profile_url(url_name: str, cfbd_id: int | str) -> str | None:
    """Return the profile page URL, or ``None`` until that page exists.

    Profiles (E11) own the ``stats:team`` and ``stats:player`` URL names, the
    same way the navigation waits for its pages.
    """
    try:
        return reverse(url_name, kwargs={"cfbd_id": cfbd_id})
    except NoReverseMatch:
        return None


@dataclass(frozen=True, slots=True, kw_only=True)
class TeamHit:
    """A team that matched the query."""

    team: Team

    @property
    def url(self) -> str | None:
        """Return the team's profile URL, if that page exists."""
        return profile_url("stats:team", self.team.cfbd_id)


@dataclass(frozen=True, slots=True, kw_only=True)
class PlayerHit:
    """A player that matched, with the most recent roster row for context."""

    player: Player
    latest: PlayerSeason | None

    @property
    def url(self) -> str | None:
        """Return the player's profile URL, if that page exists."""
        return profile_url("stats:player", self.player.cfbd_id)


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
    return tuple(TeamHit(team=team) for team in rows)


def search_players(query: str, limit: int = DEFAULT_LIMIT) -> tuple[PlayerHit, ...]:
    """Return players whose name matches ``query``, best first."""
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
