"""The public rankings gallery: what is listed, in which order, and how forks are credited."""

import logging
from dataclasses import dataclass
from enum import StrEnum

from django.db.models import Count, QuerySet

from accounts.services.member_names import member_name
from rankings.models import RankingConfig
from rankings.services.access import Actor, can_view, listed_rankings

logger = logging.getLogger(__name__)


class GallerySort(StrEnum):
    """The orders the gallery offers."""

    NEWEST = "newest"
    MOST_FORKED = "forked"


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
