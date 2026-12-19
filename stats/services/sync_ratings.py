"""Sync the computer ratings (SP+, FPI, SRS, Elo) from CFBD's ``/ratings``.

CFBD serves only the latest value of each system, so the weekly series is our
own. Each run reads the four endpoints and stores one snapshot per system,
labelled with the week the data was read in: the run's week, or for a
whole-season run the latest week with a game that has kicked off. Snapshots
are write-once (a later read of the same week may include games that came
after), and ``available_from`` is the moment we first stored it, so a backfill
can never feed a past pick (ADR 0005, ``model-integrity``).

Teams are matched by school or alternate name, as in the team stats sync.
"""

import logging
from dataclasses import dataclass

from django.utils import timezone

from stats.models import Game, RatingSystem, Season, SeasonType, TeamRating
from stats.services.cfbd_client import JSONValue
from stats.services.sync_registry import (
    GAMES,
    RATINGS,
    SyncContext,
    SyncResult,
    registry,
)
from stats.services.sync_team_season_stats import _number, _rows, _team_season_ids

logger = logging.getLogger(__name__)

# CFBD's pseudo-team row holding the national averages, not a team's rating.
NATIONAL_AVERAGES = "nationalaverages"

# One endpoint per system, and the field that holds the rating in its rows.
ENDPOINTS: dict[RatingSystem, tuple[str, str]] = {
    RatingSystem.SP: ("/ratings/sp", "rating"),
    RatingSystem.FPI: ("/ratings/fpi", "fpi"),
    RatingSystem.SRS: ("/ratings/srs", "rating"),
    RatingSystem.ELO: ("/ratings/elo", "elo"),
}


@dataclass(frozen=True, slots=True)
class Release:
    """The week a snapshot is labelled with."""

    season_type: SeasonType
    week: int


def parse_ratings(payload: JSONValue, endpoint: str, field: str) -> dict[str, float]:
    """Map school name to rating from a ``/ratings`` body.

    Rows without a team name (CFBD's national-average row has none) or a numeric
    rating are skipped; a repeated team keeps its last value.
    """
    ratings: dict[str, float] = {}
    for row in _rows(payload, endpoint):
        team, value = row.get("team"), _number(row.get(field))
        if isinstance(team, str) and value is not None:
            ratings[team] = value
    return ratings


def describe_empty(payload: JSONValue, field: str) -> str:
    """Say why a ``/ratings`` body parsed to nothing, for the warning.

    Tells an empty list (CFBD has no rows, or a snapshot did not record the
    request) from rows that lack a team or a numeric ``field``.
    """
    if not isinstance(payload, list):
        return f"body is {type(payload).__name__}, not a list"
    if not payload:
        return (
            "the response is an empty list (CFBD has no rows yet, or a "
            "snapshot did not hold this request)"
        )
    first = payload[0]
    keys = sorted(first) if isinstance(first, dict) else type(first).__name__
    return (
        f"{len(payload)} rows but none with a team and a numeric {field!r}; "
        f"the first row has {keys}"
    )


def resolve_release(context: SyncContext) -> Release:
    """Return the week the snapshot is labelled with.

    A run narrowed to a week uses it. A whole-season run uses the latest stored
    game that has kicked off (so a finished season is labelled with its last
    postseason week), and falls back to regular-season week 0 before any has.
    """
    if context.week is not None:
        return Release(SeasonType.REGULAR, context.week)
    games = Game.objects.filter(
        season_id=context.season,
        start_date__isnull=False,
        start_date__lte=timezone.now(),
        week__isnull=False,
    ).values_list("season_type", "week")
    order = {SeasonType.REGULAR: 0, SeasonType.POSTSEASON: 1}
    latest = max(games, key=lambda g: (order.get(g[0], 2), g[1]), default=None)
    if latest is None:
        return Release(SeasonType.REGULAR, 0)
    return Release(SeasonType(latest[0]), latest[1])


def _store(
    context: SyncContext,
    release: Release,
    system: RatingSystem,
    ratings: dict[str, float],
) -> int:
    """Store one system's snapshot; return the rows written (0 if it exists)."""
    names = _team_season_ids(context.season)
    now = timezone.now()
    rows: list[TeamRating] = []
    for school, value in ratings.items():
        if school.lower() == NATIONAL_AVERAGES:
            logger.info("Skipping the national averages row (%s)", system)
            continue
        team_season_id = names.get(school.lower())
        if team_season_id is None:
            logger.warning(
                "No %d team season for rated team %r (%s); skipped",
                context.season,
                school,
                system,
            )
            continue
        rows.append(
            TeamRating(
                season_id=context.season,
                season_type=release.season_type,
                week=release.week,
                system=system,
                team_season_id=team_season_id,
                value=value,
                first_seen_at=now,
                available_from=now,
            )
        )
    # Write-once: a team already stored for this snapshot keeps its value and
    # its first_seen_at, so no later read can rewrite what a pick relied on.
    snapshot = TeamRating.objects.filter(
        season_id=context.season,
        season_type=release.season_type,
        week=release.week,
        system=system,
    )
    before = snapshot.count()
    TeamRating.objects.bulk_create(rows, ignore_conflicts=True)
    return snapshot.count() - before


def sync_ratings(context: SyncContext) -> SyncResult:
    """Sync the four rating systems for ``context.season``.

    Costs 4 CFBD calls per run, one per system. Rerunning in the same week
    writes nothing new.
    """
    if not context.season:
        return SyncResult()
    release = resolve_release(context)
    written = 0
    Season.objects.get_or_create(year=context.season)
    for system, (endpoint, field) in ENDPOINTS.items():
        payload = context.client.get(endpoint, {"year": context.season})
        ratings = parse_ratings(payload, endpoint, field)
        if not ratings:
            logger.warning(
                "CFBD %s returned no ratings for %d: %s",
                endpoint,
                context.season,
                describe_empty(payload, field),
            )
            continue
        written += _store(context, release, system, ratings)
    weeks = frozenset({release.week}) if written else frozenset()
    return SyncResult(rows_upserted=written, weeks=weeks)


registry.register(
    RATINGS, sync_ratings, depends_on=[GAMES], season_calls=4, week_calls=4
)
