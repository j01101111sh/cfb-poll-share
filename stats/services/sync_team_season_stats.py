"""Sync season-long team stats and advanced metrics from CFBD.

Three requests per run: ``/stats/season`` (box-score totals),
``/stats/season/advanced`` (PPA, success rate, explosiveness, havoc and more)
and ``/ratings/sp`` (the SP+ rating strength of record is built on, ADR 0008).
All identify teams by school name only, so rows are matched to the season's
``TeamSeason`` rows by name or alternate name.

Values are stored as ``TeamSeasonStat`` rows keyed to ``StatDefinition`` and
are latest-value snapshots (ADR 0005). A field that has no definition is
logged once per run, never dropped silently.
"""

import logging
import math
from collections import defaultdict
from collections.abc import Iterator

from stats.models import StatDefinition, StatEntity, TeamSeason, TeamSeasonStat
from stats.services.cfbd_client import JSONValue
from stats.services.diff_upsert import diff_upsert
from stats.services.sync_registry import (
    TEAMS,
    SyncContext,
    SyncResult,
    registry,
)

logger = logging.getLogger(__name__)

TEAM_SEASON_STATS = "team_season_stats"
BASIC_ENDPOINT = "stats/season"
ADVANCED_ENDPOINT = "stats/season/advanced"
RATINGS_ENDPOINT = "ratings/sp"

# Advanced stats nest by side then topic; each side becomes a path prefix.
_ADVANCED_SIDES = ("offense", "defense")

type RawValues = dict[str, dict[str, float]]


def _number(value: JSONValue) -> float | None:
    """Return ``value`` as a finite float, or None if it is not a number."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _rows(payload: JSONValue, endpoint: str) -> list[dict[str, JSONValue]]:
    """Return the objects in a list payload, logging anything else."""
    if not isinstance(payload, list):
        logger.error(
            "CFBD %s returned %s, not a list", endpoint, type(payload).__name__
        )
        return []
    return [row for row in payload if isinstance(row, dict)]


def _flatten(
    node: dict[str, JSONValue], prefix: str
) -> Iterator[tuple[str, JSONValue]]:
    """Yield ``(dotted.path, leaf)`` for every leaf under ``node``."""
    for key, value in node.items():
        path = f"{prefix}.{key}"
        if isinstance(value, dict):
            yield from _flatten(value, path)
        else:
            yield path, value


def parse_basic(payload: JSONValue) -> RawValues:
    """Map school name to ``{statName: value}`` from a ``/stats/season`` body.

    Rows without a team, a stat name or a numeric value are skipped.
    """
    teams: RawValues = defaultdict(dict)
    skipped = 0
    for row in _rows(payload, BASIC_ENDPOINT):
        team, name = row.get("team"), row.get("statName")
        value = _number(row.get("statValue"))
        if not isinstance(team, str) or not isinstance(name, str) or value is None:
            skipped += 1
            continue
        teams[team][name] = value
    if skipped:
        logger.warning("CFBD %s: skipped %d unusable rows", BASIC_ENDPOINT, skipped)
    return dict(teams)


def parse_advanced(payload: JSONValue) -> RawValues:
    """Map school name to ``{dotted.path: value}`` from an advanced-stats body.

    ``{"offense": {"havoc": {"total": 0.1}}}`` becomes ``offense.havoc.total``.
    Non-numeric leaves (null, for example) are skipped.
    """
    teams: RawValues = defaultdict(dict)
    for row in _rows(payload, ADVANCED_ENDPOINT):
        team = row.get("team")
        if not isinstance(team, str):
            logger.warning("CFBD %s: skipped a row without a team", ADVANCED_ENDPOINT)
            continue
        for side in _ADVANCED_SIDES:
            node = row.get(side)
            if not isinstance(node, dict):
                continue
            for path, leaf in _flatten(node, side):
                value = _number(leaf)
                if value is not None:
                    teams[team][path] = value
    return dict(teams)


def parse_ratings(payload: JSONValue) -> RawValues:
    """Map school name to ``{"rating": SP+}`` from a ``/ratings/sp`` body.

    Rows without a team name (CFBD's national-average row has none) or a
    numeric rating are skipped.
    """
    teams: RawValues = {}
    for row in _rows(payload, RATINGS_ENDPOINT):
        team, rating = row.get("team"), _number(row.get("rating"))
        if isinstance(team, str) and rating is not None:
            teams[team] = {"rating": rating}
    return teams


def _team_season_ids(season: int) -> dict[str, int]:
    """Map lowercase school and alternate names to ``TeamSeason`` ids."""
    names: dict[str, int] = {}
    queryset = TeamSeason.objects.filter(season_id=season).select_related("team")
    for team_season in queryset:
        team = team_season.team
        # Official names win over another team's alternate name.
        for alias in team.alternate_names:
            if isinstance(alias, str):
                names.setdefault(alias.lower(), team_season.pk)
    for team_season in queryset:
        names[team_season.team.school.lower()] = team_season.pk
    return names


def _definitions() -> dict[tuple[str, str], StatDefinition]:
    """Map ``(endpoint, source field)`` to each live synced team stat."""
    return {
        (d.source_endpoint, d.source_field): d
        for d in StatDefinition.objects.filter(
            entity=StatEntity.TEAM, is_derived=False, deprecated=False
        )
    }


def build_facts(
    season: int,
    basic: RawValues,
    advanced: RawValues,
    ratings: RawValues | None = None,
) -> list[TeamSeasonStat]:
    """Turn parsed responses into unsaved stat rows for ``season``.

    Teams CFBD returns that are not in the season's FBS/FCS list are skipped
    and counted. Each ``(endpoint, field)`` with no definition is logged once.
    """
    team_ids = _team_season_ids(season)
    definitions = _definitions()
    facts: list[TeamSeasonStat] = []
    unknown: dict[str, set[str]] = {}
    unmatched: set[str] = set()

    sources = (
        (BASIC_ENDPOINT, basic),
        (ADVANCED_ENDPOINT, advanced),
        (RATINGS_ENDPOINT, ratings or {}),
    )
    for endpoint, by_team in sources:
        for school, values in by_team.items():
            team_season_id = team_ids.get(school.lower())
            for field, value in values.items():
                definition = definitions.get((endpoint, field))
                if definition is None:
                    unknown.setdefault(endpoint, set()).add(field)
                elif team_season_id is None:
                    unmatched.add(school)
                else:
                    facts.append(
                        TeamSeasonStat(
                            team_season_id=team_season_id,
                            stat_definition=definition,
                            value=value,
                        )
                    )
    for endpoint, fields in sorted(unknown.items()):
        logger.warning(
            "CFBD %s has %d field(s) with no StatDefinition, not stored: %s",
            endpoint,
            len(fields),
            ", ".join(sorted(fields)),
        )
    if unmatched:
        logger.info(
            "CFBD stats for %d teams outside the %d FBS/FCS list were skipped",
            len(unmatched),
            season,
        )
    return facts


def sync_team_season_stats(context: SyncContext) -> SyncResult:
    """Sync team season and advanced stats for ``context.season``.

    Costs three CFBD calls per run, whatever the week: the figures are season
    to date, so each run refreshes them in place. Rerunning against an
    unchanged source writes nothing.
    """
    if not TeamSeason.objects.filter(season_id=context.season).exists():
        logger.error("No teams stored for %d; sync teams first", context.season)
        return SyncResult()

    params = {"year": context.season}
    basic = parse_basic(context.client.get(BASIC_ENDPOINT, params))
    advanced = parse_advanced(context.client.get(ADVANCED_ENDPOINT, params))
    ratings = parse_ratings(context.client.get(RATINGS_ENDPOINT, params))
    facts = build_facts(context.season, basic, advanced, ratings)
    if not facts:
        logger.error("CFBD returned no usable team stats for %d", context.season)
        return SyncResult()

    counts = diff_upsert(
        TeamSeasonStat.objects.filter(team_season__season_id=context.season),
        facts,
        key_fields=["team_season", "stat_definition"],
        update_fields=["value"],
    )
    return SyncResult(rows_upserted=counts.written)


registry.register(
    TEAM_SEASON_STATS,
    sync_team_season_stats,
    depends_on=[TEAMS],
    season_calls=3,
    week_calls=3,
)
