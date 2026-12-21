"""The public rankings gallery: what is listed, in which order, and how forks are credited."""

import logging
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum

from django.db.models import Count, Q, QuerySet
from django.utils import timezone

from accounts.services.member_names import member_name
from rankings.models import RankingConfig
from rankings.services.access import (
    Actor,
    can_view,
    listed_rankings,
    owned_rankings,
)
from rankings.services.ranking_results import build_results

logger = logging.getLogger(__name__)


class GallerySort(StrEnum):
    """The orders the gallery offers."""

    NEWEST = "newest"
    MOST_FORKED = "forked"


class GalleryTab(StrEnum):
    """The views of the rankings page."""

    EXPLORE = "explore"
    ALL = "all"
    MINE = "mine"


FEATURED_DAYS = 30
FEATURED_TOP = 5
LATEST_COUNT = 5


@dataclass(frozen=True, slots=True, kw_only=True)
class ForkCredit:
    """Who a ranking was forked from, ready to show on a page."""

    title: str
    owner_name: str
    # ``None`` when the viewer may not open the original, so there is no link.
    url_slug: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class GalleryEntry:
    """One ranking in the gallery."""

    config: RankingConfig
    owner_name: str
    fork_count: int
    credit: ForkCredit | None


def parse_sort(value: str | None) -> GallerySort:
    """Return the sort named by ``value``; anything unknown means newest."""
    try:
        return GallerySort(value)
    except ValueError:
        return GallerySort.NEWEST


def gallery_queryset(user: Actor, sort: GallerySort) -> QuerySet[RankingConfig]:
    """Return the listed rankings ordered by ``sort``, with a ``fork_count``.

    Built on ``listed_rankings`` so link-only and hidden rankings never show.
    Ties fall back to newest, then id, so paging is stable.
    """
    queryset = (
        listed_rankings(user)
        .select_related("owner", "forked_from", "forked_from__owner")
        .annotate(fork_count=Count("forks"))
    )
    if sort is GallerySort.MOST_FORKED:
        return queryset.order_by("-fork_count", "-created_at", "-id")
    return queryset.order_by("-created_at", "-id")


def fork_credit(user: Actor, config: RankingConfig) -> ForkCredit | None:
    """Return the credit line for ``config``, or ``None`` if it is not a fork.

    A source the viewer may not open (hidden by staff) is still credited by
    name so the lineage reads right, but gets no link.
    """
    source = config.forked_from
    if source is None:
        return None
    return ForkCredit(
        title=source.title,
        owner_name=member_name(source.owner),
        url_slug=source.slug if can_view(user, source) else None,
    )


def build_entry(user: Actor, config: RankingConfig) -> GalleryEntry:
    """Wrap an annotated gallery row for a template."""
    return GalleryEntry(
        config=config,
        owner_name=member_name(config.owner),
        fork_count=int(getattr(config, "fork_count", 0)),
        credit=fork_credit(user, config),
    )


def parse_tab(value: str | None) -> GalleryTab:
    """Return the tab named by ``value``; anything unknown means explore."""
    try:
        return GalleryTab(value)
    except ValueError:
        return GalleryTab.EXPLORE


def owned_queryset(user: Actor) -> QuerySet[RankingConfig]:
    """Return the viewer's own rankings, newest first, with a ``fork_count``.

    Unlike the gallery this includes the viewer's ``link_only`` rankings, and
    only theirs: it is the private "my rankings" list.
    """
    return (
        owned_rankings(user)
        .filter(hidden_by_staff=False)
        .select_related("owner", "forked_from", "forked_from__owner")
        .annotate(fork_count=Count("forks"))
        .order_by("-created_at", "-id")
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class FeaturedEntry:
    """The ranking spotlighted on the explore tab, with its current top teams."""

    entry: GalleryEntry
    heading: str
    top_teams: tuple[str, ...]


def top_teams(config: RankingConfig, count: int = FEATURED_TOP) -> tuple[str, ...]:
    """Return the names of ``config``'s top ``count`` teams, or none if it can't be scored.

    Scoring is cached and reads only stored data, so this never calls CFBD. A
    ranking that fails to score (for example, a season with no data yet) just
    shows no preview rather than breaking the page.
    """
    try:
        rows = build_results(config).rows[:count]
    except Exception:  # a broken recipe must not break the page
        logger.warning("Could not preview ranking %s", config.pk, exc_info=True)
        return ()
    return tuple(row.team for row in rows)


def featured_ranking(user: Actor) -> FeaturedEntry | None:
    """Pick the ranking to spotlight: most forked in the last 30 days.

    With no recent forks it falls back to the most forked ever, then to the
    newest, and the heading says which one it is. ``None`` when nothing is listed.
    """
    since = timezone.now() - timedelta(days=FEATURED_DAYS)
    queryset = (
        listed_rankings(user)
        .select_related("owner", "forked_from", "forked_from__owner")
        .annotate(
            fork_count=Count("forks"),
            recent_forks=Count("forks", filter=Q(forks__created_at__gte=since)),
        )
    )
    best = queryset.order_by(
        "-recent_forks", "-fork_count", "-created_at", "-id"
    ).first()
    if best is None:
        return None
    recent = int(getattr(best, "recent_forks", 0))
    if recent:
        heading = "Most forked this month"
    elif int(getattr(best, "fork_count", 0)):
        heading = "Most forked"
    else:
        heading = "Newest"
    return FeaturedEntry(
        entry=build_entry(user, best), heading=heading, top_teams=top_teams(best)
    )


def latest_rankings(
    user: Actor, *, exclude_pk: int | None = None
) -> list[GalleryEntry]:
    """Return the newest listed rankings for the explore tab, minus the featured one."""
    queryset = gallery_queryset(user, GallerySort.NEWEST)
    if exclude_pk is not None:
        queryset = queryset.exclude(pk=exclude_pk)
    return [build_entry(user, c) for c in queryset[:LATEST_COUNT]]
