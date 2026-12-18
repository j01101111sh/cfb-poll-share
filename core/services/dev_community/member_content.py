"""Pins and saved leaderboard views for the demo members.

Both go through the normal services (``set_favorite``, ``create_view``), so the
personalized home page and the account menu have something to show.
"""

import logging

from accounts.models import User
from core.services.dev_community.demo_season import DemoSeason
from core.services.dev_community.predictive_models import ModelSet
from core.services.dev_community.users import AVA, BEN, CLEO, DAN
from core.services.favorites import FavoriteError, FavoriteKind, set_favorite
from stats.models import Conference, LeaderboardBoard, SavedLeaderboardView, Team
from stats.services.leaderboard_tabs import TABS
from stats.services.saved_views import InvalidSavedViewError, create_view

logger = logging.getLogger(__name__)


def _pin(user: User, kind: FavoriteKind, pk: int) -> None:
    """Pin an item, ignoring one that cannot be pinned."""
    try:
        set_favorite(user, kind, pk, pinned=True)
    except FavoriteError:
        logger.warning("Could not pin %s %s for user %s", kind.value, pk, user.pk)


def seed_member_content(
    users: dict[str, User], models: ModelSet, season: DemoSeason
) -> None:
    """Pin teams, a conference and models, and save a leaderboard view each."""
    teams = list(
        Team.objects.filter(team_seasons__season_id=season.year).order_by("school")[:6]
    )
    conference = Conference.objects.order_by("name").first()
    for index, username in enumerate((AVA, BEN, CLEO, DAN)):
        for team in teams[index : index + 3]:
            _pin(users[username], FavoriteKind.TEAM, team.pk)
        if conference is not None:
            _pin(users[username], FavoriteKind.CONFERENCE, conference.pk)
    if models.main is not None:
        for username in (BEN, CLEO, DAN):
            _pin(users[username], FavoriteKind.MODEL, models.main.pk)
    tab = TABS[0]
    for username, name in ((BEN, "My team columns"), (DAN, "Quick look")):
        if SavedLeaderboardView.objects.filter(
            user=users[username], name=name
        ).exists():
            continue
        try:
            create_view(
                users[username],
                name,
                LeaderboardBoard.TEAM,
                tab.slug,
                ",".join(tab.stat_keys[:3]),
                {},
            )
        except InvalidSavedViewError:
            logger.warning("Saved view %r skipped", name)
