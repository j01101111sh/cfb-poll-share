"""Team abbreviations as profile URL codes.

A team's code is its CFBD abbreviation in upper case. Only a non-blank
abbreviation that no other team shares (ignoring case) is a code, so a code
always names exactly one team. Every other team stays on its pk URL.
"""

import logging
from collections.abc import Iterable

from django.db.models import Count
from django.db.models.functions import Upper
from django.urls import reverse

from stats.models import Team

logger = logging.getLogger(__name__)

TEAM_PROFILE = "stats:team-profile"
TEAM_PROFILE_CODE = "stats:team-profile-code"


def canonical_code(team: Team) -> str | None:
    """Return ``team``'s URL code, or None when it is blank or shared."""
    code = team.abbreviation.strip().upper()
    if not code or code.isdigit():
        return None
    sharing = Team.objects.annotate(code=Upper("abbreviation")).filter(code=code)
    if sharing.count() > 1:
        logger.warning("Abbreviation %s is shared by several teams", code)
        return None
    return code


def resolve_code(code: str) -> Team | None:
    """Return the team whose URL code is ``code`` (any case), or None."""
    team = (
        Team.objects.annotate(upper=Upper("abbreviation"))
        .filter(upper=code.strip().upper())
        .first()
    )
    if team is None or canonical_code(team) is None:
        return None
    return team


def team_path(team: Team) -> str:
    """Return the canonical profile path of ``team``: its code, else its pk."""
    code = canonical_code(team)
    if code is None:
        return reverse(TEAM_PROFILE, kwargs={"pk": team.pk})
    return reverse(TEAM_PROFILE_CODE, kwargs={"code": code})


def team_paths(teams: Iterable[Team]) -> dict[int, str]:
    """Return the canonical profile path by team pk, using one query for all.

    Use this over ``team_path`` for a list, so each row costs no query of its own.
    """
    teams = list(teams)
    codes = {t.abbreviation.strip().upper() for t in teams} - {""}
    counts = dict(
        Team.objects.annotate(code=Upper("abbreviation"))
        .filter(code__in=codes)
        .values_list("code")
        .annotate(n=Count("pk"))
    )
    paths: dict[int, str] = {}
    for team in teams:
        code = team.abbreviation.strip().upper()
        if code and not code.isdigit() and counts.get(code, 0) == 1:
            paths[team.pk] = reverse(TEAM_PROFILE_CODE, kwargs={"code": code})
        else:
            paths[team.pk] = reverse(TEAM_PROFILE, kwargs={"pk": team.pk})
    return paths
