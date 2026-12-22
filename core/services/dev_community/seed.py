"""Run the whole community seed, one concern at a time."""

import logging
from dataclasses import dataclass

from django.db import transaction

from accounts.models import User
from core.services.dev_community.admin_notifications import seed_admin_notifications
from core.services.dev_community.brackets import seed_brackets
from core.services.dev_community.comments import seed_comments
from core.services.dev_community.demo_schedule import seed_demo_schedule
from core.services.dev_community.demo_season import pick_season
from core.services.dev_community.forum import seed_forum
from core.services.dev_community.member_content import seed_member_content
from core.services.dev_community.ops import seed_ops
from core.services.dev_community.predictive_models import seed_models
from core.services.dev_community.rankings import seed_rankings
from core.services.dev_community.users import DEMO_USERS, seed_users
from forum.models import Post, Thread
from predictions.models import Bracket, HumanBracket, ModelComment, PredictiveModel
from rankings.models import RankingConfig
from stats.services import seed_dev_data

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class CommunityReport:
    """The totals of the demo content after a run (made now or earlier)."""

    season: int
    users: int
    rankings: int
    models: int
    brackets: int
    entries: int
    threads: int
    posts: int
    comments: int
    admins: int

    def summary(self) -> str:
        """Return what the command prints: the totals, and a hint without an admin."""
        hint = (
            ""
            if self.admins
            else (
                "\nNo admin account yet: create one, then run seed_dev_community "
                "again to give it a notification."
            )
        )
        return (
            f"Community seed for {self.season}: {self.users} users, "
            f"{self.rankings} rankings, {self.models} models, "
            f"{self.brackets} model brackets and {self.entries} entries, "
            f"{self.threads} forum threads ({self.posts} posts), "
            f"{self.comments} model comments. No CFBD calls made.{hint}"
        )


def seed_community(*, demo_games: bool = True) -> CommunityReport:
    """Seed the demo community; running it again changes nothing.

    ``demo_games`` adds the synthetic schedule when the season is the thin
    sample (never on a full season); turn it off to build on the games as they are.

    Raises:
        SeedRefusedError: Outside the dev and test settings.
        NoDemoSeasonError: When the warehouse has no finished games.
    """
    seed_dev_data.check_allowed(force=True)
    season = pick_season()
    with transaction.atomic():
        if demo_games:
            seed_demo_schedule(season)
        users = seed_users()
        rankings = seed_rankings(season, users)
    models = seed_models(users, rankings, season)
    seed_brackets(users, models, season)
    seed_forum(users, rankings, season)
    admins = seed_admin_notifications(users)
    seed_comments(users, models)
    seed_member_content(users, models, season)
    seed_ops()
    demo = User.objects.filter(username__in=[u.username for u in DEMO_USERS])
    return CommunityReport(
        season=season.year,
        users=demo.count(),
        rankings=RankingConfig.objects.filter(owner__in=demo).count(),
        models=PredictiveModel.objects.filter(owner__in=demo).count(),
        brackets=Bracket.objects.filter(owner__in=demo).count(),
        entries=HumanBracket.objects.filter(owner__in=demo).count(),
        threads=Thread.objects.filter(author__in=demo).count(),
        posts=Post.objects.filter(author__in=demo).count(),
        comments=ModelComment.objects.filter(author__in=demo).count(),
        admins=admins,
    )
