"""Content of the home page: what the site does, plus a few live items.

Everything here reads the local database only, never CFBD, and every query is
bounded by a fixed limit so the page costs the same however much data exists.
"""

import logging
from dataclasses import dataclass

from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.auth.models import AnonymousUser
from django.urls import NoReverseMatch, reverse

from accounts.services.registration import RegistrationMode, registration_mode
from core.services.home_favorites import FavoritesHome, build_favorites_home
from rankings.services.gallery import (
    GalleryEntry,
    GallerySort,
    build_entry,
    gallery_queryset,
)
from stats.services.team_leaderboard_page import build_team_leaderboard

logger = logging.getLogger(__name__)

FEATURED_RANKINGS = 3
TOP_TEAMS = 5

type Viewer = AbstractBaseUser | AnonymousUser | None


@dataclass(frozen=True, slots=True, kw_only=True)
class SectionSpec:
    """A site section the home page describes, before its URL is resolved."""

    url_name: str
    title: str
    summary: str
    bullets: tuple[str, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class Section:
    """A live section: its spec plus the URL it links to."""

    spec: SectionSpec
    url: str


# Keyed by the same URL names as ``core.services.navigation.PRIMARY_NAV``, so a
# section whose page has not shipped yet is left out instead of linking nowhere.
SECTIONS: tuple[SectionSpec, ...] = (
    SectionSpec(
        url_name="stats:leaderboards",
        title="Stat leaderboards",
        summary="Sort and filter team and player stats for every FBS and FCS season.",
        bullets=(
            "Offense, defense, special teams and efficiency",
            "Minimum sample sizes keep small samples off the top",
            "Every view is a shareable link",
        ),
    ),
    SectionSpec(
        url_name="rankings:index",
        title="Custom rankings",
        summary="Weight the stats you trust and rank teams your way.",
        bullets=(
            "Z-scores or percentiles put stats on one scale",
            "Warnings when two stats count the same thing",
            "Compare your top 25 with the AP, Coaches and CFP polls",
        ),
    ),
    SectionSpec(
        url_name="predictions:index",
        title="Graded predictions",
        summary="Turn a ranking into a model and see how it does against Vegas.",
        bullets=(
            "Picks lock before kickoff, with no hindsight",
            "Locked models never change; edits start a new version",
            "Graded against the spread and the polls every week",
        ),
    ),
)


@dataclass(frozen=True, slots=True, kw_only=True)
class TopTeam:
    """One row of the leaderboard teaser."""

    rank: object
    name: object
    value: object


@dataclass(frozen=True, slots=True, kw_only=True)
class HomeContent:
    """Everything the home template renders."""

    sections: tuple[Section, ...]
    featured_rankings: tuple[GalleryEntry, ...]
    top_teams: tuple[TopTeam, ...]
    top_teams_label: str
    can_sign_up: bool
    invite_only: bool
    favorites: FavoritesHome | None = None


def live_sections() -> tuple[Section, ...]:
    """Return the sections whose pages exist, in display order."""
    found: list[Section] = []
    for spec in SECTIONS:
        try:
            found.append(Section(spec=spec, url=reverse(spec.url_name)))
        except NoReverseMatch:
            logger.debug("Home page skips %s: no URL yet", spec.url_name)
    return tuple(found)


def _top_teams() -> tuple[tuple[TopTeam, ...], str]:
    """Return the first rows of the default team leaderboard and its stat label."""
    board = build_team_leaderboard({}, None)
    if board.table is None:
        return (), ""
    teams = tuple(
        # Columns are rank, team, then the sort stat (see the team leaderboard table).
        TopTeam(rank=row[0].value, name=row[1].value, value=row[2].value)
        for row in board.table.rows[:TOP_TEAMS]
    )
    return teams, board.sort_label


def build_home(user: Viewer) -> HomeContent:
    """Gather the home page for ``user``.

    Rankings are only listed to signed-in members (see ``listed_rankings``), so
    a signed-out visitor gets an empty list and the template shows a sign-in
    prompt instead.
    """
    entries = tuple(
        build_entry(user, config)
        for config in gallery_queryset(user, GallerySort.MOST_FORKED)[
            :FEATURED_RANKINGS
        ]
    )
    teams, label = _top_teams()
    mode = registration_mode()
    return HomeContent(
        sections=live_sections(),
        featured_rankings=entries,
        top_teams=teams,
        top_teams_label=label,
        can_sign_up=mode is RegistrationMode.OPEN,
        invite_only=mode is RegistrationMode.INVITE_ONLY,
        favorites=build_favorites_home(user)
        if user is not None and user.is_authenticated
        else None,
    )
