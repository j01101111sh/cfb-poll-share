"""Resolve what a new thread is linked to (a ranking, a team or a game)."""

import re

from django.core.exceptions import ValidationError

from accounts.models import User
from forum.services.posting import ThreadLinks
from rankings.models import RankingConfig
from rankings.services import access as ranking_access
from stats.models import Game, Team

# A permalink such as https://host/r/<slug>/ or just the slug.
_RANKING_REF = re.compile(r"(?:/r/)?(?P<slug>[A-Za-z0-9_-]{4,16})/?$")


def resolve_ranking(user: User, reference: str) -> RankingConfig:
    """Return the ranking named by ``reference``, a permalink or a slug.

    Raises:
        ValidationError: If it names nothing the member is allowed to open, so
            a thread can never confirm that a hidden ranking exists.
    """
    match = _RANKING_REF.search(reference.strip().split("?")[0].split("#")[0])
    config = (
        RankingConfig.objects.filter(slug=match.group("slug")).first()
        if match
        else None
    )
    if config is None or not ranking_access.can_view(user, config):
        raise ValidationError("No ranking you can open matches that link.")
    return config


def build_links(
    user: User,
    *,
    ranking: str = "",
    team_id: int | None = None,
    game_id: int | None = None,
) -> ThreadLinks:
    """Validate the optional links of a new thread.

    Raises:
        ValidationError: If a link points at something that does not exist or
            that the member may not open.
    """
    ranking_id = resolve_ranking(user, ranking).pk if ranking.strip() else None
    if team_id is not None and not Team.objects.filter(pk=team_id).exists():
        raise ValidationError("That team does not exist.")
    if game_id is not None and not Game.objects.filter(pk=game_id).exists():
        raise ValidationError("That game does not exist.")
    return ThreadLinks(ranking_id=ranking_id, team_id=team_id, game_id=game_id)
