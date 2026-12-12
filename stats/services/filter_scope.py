"""Make the conference and division filters constrain each other (#569).

A conference belongs to one division in a season (FBS or FCS), so "Big Ten
and FCS" can never match a team. The two filters are resolved together: the
division narrows the conference list, and a chosen conference narrows the
division list. A selection the other filter rules out is dropped, whether it
came from a stale form or a hand-edited URL.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass

from stats.forms.team_leaderboard_filters import ALL
from stats.models import Classification, Conference, TeamSeason

logger = logging.getLogger(__name__)

DEFAULT_DIVISION = Classification.FBS.value
DIVISIONS: tuple[tuple[str, str], ...] = (
    (Classification.FBS.value, "FBS"),
    (Classification.FCS.value, "FCS"),
    (ALL, "All divisions"),
)


@dataclass(frozen=True, slots=True, kw_only=True)
class FilterScope:
    """The consistent conference and division choices for one season."""

    division: str
    conference: Conference | None
    conferences: tuple[Conference, ...]
    divisions: tuple[tuple[str, str], ...]


def conferences_for(season: int, division: str) -> list[Conference]:
    """Return the conferences with teams in ``season`` and ``division``."""
    teams = Conference.objects.filter(team_seasons__season_id=season)
    if division != ALL:
        teams = teams.filter(team_seasons__classification=division)
    return list(teams.distinct().order_by("name"))


def conference_divisions(season: int, conference: Conference) -> set[str]:
    """Return the divisions ``conference`` has teams in during ``season``."""
    found = (
        TeamSeason.objects.filter(season_id=season, conference=conference)
        .values_list("classification", flat=True)
        .distinct()
    )
    known = {value for value, _ in DIVISIONS}
    return {str(d) for d in found if d in known}


def _parse_int(value: str | None) -> int | None:
    """Parse ``value`` as an int, or None when it is missing or not a number."""
    try:
        return int(value) if value is not None and value != "" else None
    except ValueError:
        return None


def resolve_scope(
    season: int | None, division_raw: str | None, conference_raw: str | None
) -> FilterScope:
    """Resolve the raw ``division`` and ``conference`` parameters together.

    With no division in the URL, a chosen conference picks its own division.
    A conference the chosen division excludes is cleared, and once a
    conference is chosen only its division is offered.
    """
    valid = {value for value, _ in DIVISIONS}
    division = division_raw if division_raw in valid else None
    if season is None:
        return FilterScope(
            division=division or DEFAULT_DIVISION,
            conference=None,
            conferences=(),
            divisions=DIVISIONS,
        )
    requested = _parse_int(conference_raw)
    conference = (
        Conference.objects.filter(pk=requested, team_seasons__season_id=season)
        .distinct()
        .first()
        if requested is not None
        else None
    )
    divisions = DIVISIONS
    if conference is not None:
        allowed = conference_divisions(season, conference)
        if division is not None and division != ALL and division not in allowed:
            logger.debug(
                "Dropping conference %s: not in division %s", conference, division
            )
            conference = None
        elif allowed:
            # Offer only the divisions this conference plays in.
            divisions = tuple((v, label) for v, label in DIVISIONS if v in allowed)
            if division not in allowed:
                division = sorted(allowed)[0] if len(allowed) == 1 else division
    division = division or DEFAULT_DIVISION
    conferences = tuple(conferences_for(season, division))
    if conference is not None and conference not in conferences:
        # E.g. a conference with several divisions viewed under "all".
        conference = None
    return FilterScope(
        division=division,
        conference=conference,
        conferences=conferences,
        divisions=divisions,
    )


def division_choices(scope: FilterScope) -> Sequence[tuple[str, str]]:
    """Return the (value, label) pairs the division select offers."""
    return scope.divisions
