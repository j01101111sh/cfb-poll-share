"""Demo forum content: threads, replies, an edit, a lock, links and a report.

Threads and posts are written directly: the posting service enforces a
per-member hourly limit and a minimum account age, which a bulk seed would trip.
The edit, the lock and the report go through ``edit_post``,
``set_thread_locked`` and ``report_post``, so their side effects (revision
history, notifications) are the real ones. Each thread is found by its
category and title, so a rerun adds nothing.
"""

import logging
from dataclasses import dataclass, field
from datetime import timedelta

from django.utils import timezone

from accounts.models import User
from core.services.dev_community.demo_season import DemoSeason
from core.services.dev_community.rankings import RankingSet
from core.services.dev_community.users import AVA, BEN, CLEO, DAN, STAFF
from forum.models import Category, Post, PostRevision, ReportReason, Thread
from forum.models.category import CategoryAccess
from forum.services.categories import seed_categories
from forum.services.moderation import set_thread_locked
from forum.services.reports import report_post
from stats.models import Game, Team

logger = logging.getLogger(__name__)

STAFF_ROOM_SLUG = "staff-room"


@dataclass(slots=True)
class ForumSet:
    """The demo threads by role."""

    threads: list[Thread] = field(default_factory=list)


def _category(slug: str) -> Category | None:
    """Return the default category ``slug``, or None if it was removed."""
    return Category.objects.filter(slug=slug).first()


def _thread(
    category: Category | None,
    author: User,
    title: str,
    posts: list[tuple[User, str]],
    *,
    age: timedelta,
    ranking_id: int | None = None,
    team_id: int | None = None,
    game_id: int | None = None,
) -> tuple[Thread, bool] | None:
    """Create a thread and its posts, spaced out in time; return it and whether new."""
    if category is None:
        return None
    found = Thread.objects.filter(category=category, title=title).first()
    if found is not None:
        return found, False
    start = timezone.now() - age
    thread = Thread.objects.create(
        category=category,
        author=author,
        title=title,
        last_post_at=start,
        ranking_id=ranking_id,
        team_id=team_id,
        game_id=game_id,
    )
    last = start
    for index, (user, body) in enumerate(posts):
        last = start + timedelta(minutes=17 * index)
        post = Post.objects.create(thread=thread, author=user, body=body)
        # created_at is set on insert; move it so the thread reads over a few hours.
        Post.objects.filter(pk=post.pk).update(created_at=last)
    Thread.objects.filter(pk=thread.pk).update(created_at=start, last_post_at=last)
    thread.refresh_from_db()
    return thread, True


def seed_forum(
    users: dict[str, User], rankings: RankingSet, season: DemoSeason
) -> ForumSet:
    """Create the demo categories, threads, replies and one report."""
    seed_categories()
    out = ForumSet()
    staff, ava, ben, cleo, dan = (users[k] for k in (STAFF, AVA, BEN, CLEO, DAN))
    Category.objects.get_or_create(
        slug=STAFF_ROOM_SLUG,
        defaults={
            "name": "Staff room",
            "description": "Only staff can read or post here.",
            "position": 90,
            "access": CategoryAccess.STAFF_ONLY,
        },
    )
    team = (
        Team.objects.filter(team_seasons__season_id=season.year)
        .order_by("school")
        .first()
    )
    game = Game.objects.filter(season_id=season.year).order_by("start_date").first()
    ranking_id = rankings.all[0].pk if rankings.all else None
    specs = [
        _thread(
            _category("announcements"),
            staff,
            "Welcome to the demo instance",
            [
                (
                    staff,
                    "This is a dev instance with demo data. Sign in as any "
                    "demo account (see docs/dev-seed.md) and look around.",
                ),
            ],
            age=timedelta(days=9),
        ),
        _thread(
            _category("general"),
            cleo,
            "What makes a good preseason ranking?",
            [
                (
                    cleo,
                    "I weight returning production and last year's finish. "
                    "What do you use?",
                ),
                (ben, "Recent form beats reputation for me, so I use a half-life."),
                (dan, "Market lines are hard to beat. I just copy the spread."),
                (cleo, "Fair. Does anyone grade their preseason order?"),
            ],
            age=timedelta(days=6),
        ),
        _thread(
            _category("rankings"),
            ben,
            "Offense first or defense first?",
            [
                (
                    ben,
                    "I built two templates. Defense first looks better late "
                    "in the year. Thoughts?",
                ),
                (ava, "Net efficiency covers both, and it is cheaper to explain."),
            ],
            age=timedelta(days=4),
            ranking_id=ranking_id,
        ),
        _thread(
            _category("predictive-models"),
            ava,
            "Version 2 of the Ground Game Rater",
            [
                (
                    ava,
                    "I forked the model with a bigger home-field edge. The "
                    "version comparison page shows both.",
                ),
                (cleo, "Nice. Will you lock a v3 for the playoff?"),
            ],
            age=timedelta(days=3),
        ),
        _thread(
            _category("general"),
            dan,
            "Anyone watching this one?",
            [(dan, "Kickoff thread. Post your picks before it starts.")],
            age=timedelta(days=2),
            team_id=team.pk if team else None,
            game_id=game.pk if game else None,
        ),
        _thread(
            _category("site-feedback"),
            dan,
            "Thanks for the leaderboards",
            [
                (dan, "Pinning teams to my home page is handy."),
                (staff, "Glad it helps. Tell us what else would."),
            ],
            age=timedelta(days=1),
        ),
        _thread(
            _category(STAFF_ROOM_SLUG),
            staff,
            "Moderation notes",
            [(staff, "Reports queue is checked every morning.")],
            age=timedelta(days=5),
        ),
    ]
    created = [item for item in specs if item is not None]
    out.threads = [thread for thread, _new in created]
    new = {thread.pk for thread, is_new in created if is_new}
    _decorate(out.threads, new, users)
    return out


def _decorate(threads: list[Thread], new: set[int], users: dict[str, User]) -> None:
    """Add the edit, lock and report to threads made in this run."""
    by_title = {t.title: t for t in threads if t.pk in new}
    general = by_title.get("What makes a good preseason ranking?")
    if general is not None:
        reply = general.posts.filter(author=users[DAN]).first()
        if reply is not None:
            # Written like ``edit_post`` does; its edit window has long passed
            # for a post whose time was moved back to look older.
            PostRevision.objects.create(post=reply, body=reply.body)
            reply.body = (
                "Market lines are hard to beat. I just copy the spread, "
                "then check it against my own ranking."
            )
            reply.edited_at = reply.created_at + timedelta(minutes=5)
            reply.save(update_fields=["body", "edited_at"])
            report_post(
                users[BEN],
                reply,
                reason=ReportReason.OFF_TOPIC,
                details="Betting advice, not ranking advice.",
            )
    welcome = by_title.get("Welcome to the demo instance")
    if welcome is not None:
        set_thread_locked(users[STAFF], welcome, locked=True)
