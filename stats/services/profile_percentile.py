"""Where a team's or player's season stat ranks against a cohort.

``stat_percentile`` answers "how good is this value?" for profile pages. The
percentile runs from 0 (worst) to 100 (best) and is adjusted for polarity, so a
low turnover count is a high percentile. It uses the same rule as the
leaderboard: the share of the rest of the cohort that is strictly worse, with
ties sharing a rank (1, 2, 2, 4) and a cohort of one called the best.

Cohorts (the subject must belong to it, else the answer is None):

- ``FBS``: every FBS team, or every player on an FBS team, that season.
- ``CONFERENCE``: the subject's own conference that season.
- ``POSITION_GROUP``: FBS players in the same position group (players only).

Derived team stats rank through the same SQL expressions as the leaderboard.
The cohort is not trimmed to a minimum sample, so callers that show a rate stat
should say how many games or attempts it rests on.

A call costs 4 queries (definition, subject, own value, cohort counts).
"""

import logging
import statistics
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from django.db.models import Count, Exists, OuterRef, Q, QuerySet

from stats.models import (
    Classification,
    PlayerSeason,
    PlayerSeasonStat,
    StatDefinition,
    StatEntity,
    TeamSeason,
    TeamSeasonStat,
)
from stats.services.derived_sql import derived_value, is_rankable
from stats.services.leaderboard import PLAYER_GAMES_KEY, QualifierFilter
from stats.services.profile_games import InvalidProfileQueryError

logger = logging.getLogger(__name__)


class Cohort(StrEnum):
    """The group a value is compared with."""

    FBS = "fbs"
    CONFERENCE = "conference"
    POSITION_GROUP = "position_group"


# CFBD position codes that play alike, for the position-group cohort.
POSITION_GROUPS: dict[str, tuple[str, ...]] = {
    "QB": ("QB",),
    "RB": ("RB", "FB"),
    "WR/TE": ("WR", "TE"),
    "OL": ("OL", "OT", "OG", "C"),
    "DL": ("DL", "DE", "DT", "NT", "EDGE"),
    "LB": ("LB", "ILB", "OLB"),
    "DB": ("DB", "CB", "S", "FS", "SS"),
    "K": ("K", "PK"),
    "P": ("P",),
    "RET": ("KR", "PR"),
}


@dataclass(frozen=True, slots=True, kw_only=True)
class Percentile:
    """A value's standing in its cohort, best first."""

    cohort: Cohort
    value: float
    rank: int
    cohort_size: int
    percentile: float


def position_group(position: str) -> str | None:
    """Return the group name of a position code, or None when it has none."""
    for name, codes in POSITION_GROUPS.items():
        if position in codes:
            return name
    return None


def _team_cohort(
    definition: StatDefinition, team_season: TeamSeason, cohort: Cohort
) -> QuerySet[Any] | None:
    """Return the team cohort rows (each with ``value``), or None if not in it."""
    if cohort == Cohort.POSITION_GROUP:
        raise InvalidProfileQueryError("Teams have no position group.")
    if definition.is_derived:
        rows: QuerySet[Any] = TeamSeason.objects.annotate(
            value=derived_value(definition.key)
        ).filter(value__isnull=False)
        prefix = ""
    else:
        rows = TeamSeasonStat.objects.filter(stat_definition=definition)
        prefix = "team_season__"
    rows = rows.filter(**{f"{prefix}season_id": team_season.season_id})
    if cohort == Cohort.FBS:
        if team_season.classification != Classification.FBS:
            return None
        return rows.filter(**{f"{prefix}classification": Classification.FBS})
    if team_season.conference_id is None:
        return None
    return rows.filter(**{f"{prefix}conference_id": team_season.conference_id})


def _player_cohort(
    definition: StatDefinition, player_season: PlayerSeason, cohort: Cohort
) -> QuerySet[Any] | None:
    """Return the player cohort rows (each with ``value``), or None if not in it."""
    team = player_season.team_season
    if team.classification != Classification.FBS:
        return None
    rows: QuerySet[Any] = PlayerSeasonStat.objects.filter(
        stat_definition=definition,
        player_season__season_id=player_season.season_id,
        player_season__team_season__classification=Classification.FBS,
    )
    if cohort == Cohort.CONFERENCE:
        if team.conference_id is None:
            return None
        return rows.filter(player_season__team_season__conference_id=team.conference_id)
    if cohort == Cohort.POSITION_GROUP:
        group = position_group(player_season.position)
        if group is None:
            return None
        return rows.filter(player_season__position__in=POSITION_GROUPS[group])
    return rows


def _meeting_qualifier(
    rows: QuerySet[Any], qualifier: QualifierFilter
) -> QuerySet[Any]:
    """Keep the player cohort rows whose player season meets ``qualifier``."""
    if qualifier.stat_key == PLAYER_GAMES_KEY:
        played = PlayerSeason.objects.annotate(
            games=Count("game_stats__game", distinct=True)
        ).filter(games__gte=qualifier.minimum, pk=OuterRef("player_season_id"))
        return rows.filter(Exists(played))
    sample = PlayerSeasonStat.objects.filter(
        stat_definition__key=qualifier.stat_key,
        value__gte=qualifier.minimum,
        player_season_id=OuterRef("player_season_id"),
    )
    return rows.filter(Exists(sample))


def stat_percentile(
    entity: str,
    entity_season_id: int,
    stat_key: str,
    cohort: Cohort,
    qualifier: QualifierFilter | None = None,
) -> Percentile | None:
    """Return a season stat's standing in ``cohort``.

    ``entity_season_id`` is the ``TeamSeason`` or ``PlayerSeason`` id. Returns
    None when the subject has no value, is not in the cohort, or the cohort is
    empty. Raises ``InvalidProfileQueryError`` for an unknown stat, a stat of
    the other entity, a derived stat with no SQL expression, or a position
    group for a team.

    ``qualifier`` (players only) drops cohort members below a minimum sample,
    as the leaderboard does; a subject below it has no percentile (None).
    Passing one for a team raises ``InvalidProfileQueryError``.
    """
    if entity not in (StatEntity.TEAM, StatEntity.PLAYER):
        raise InvalidProfileQueryError(f"Unknown entity: {entity!r}.")
    definition = StatDefinition.objects.filter(key=stat_key).first()
    if definition is None:
        raise InvalidProfileQueryError(f"Unknown stat: {stat_key}.")
    if definition.entity != entity:
        raise InvalidProfileQueryError(f"{stat_key} is not a {entity} stat.")
    if definition.is_derived and not is_rankable(stat_key):
        raise InvalidProfileQueryError(f"{stat_key} cannot be ranked.")

    if qualifier is not None and entity != StatEntity.PLAYER:
        raise InvalidProfileQueryError("Only player stats have a qualifier.")

    if entity == StatEntity.TEAM:
        team_season = TeamSeason.objects.filter(pk=entity_season_id).first()
        if team_season is None:
            return None
        rows = _team_cohort(definition, team_season, cohort)
        own = "pk" if definition.is_derived else "team_season_id"
    else:
        player_season = (
            PlayerSeason.objects.select_related("team_season")
            .filter(pk=entity_season_id)
            .first()
        )
        if player_season is None:
            return None
        rows = _player_cohort(definition, player_season, cohort)
        if rows is not None and qualifier is not None:
            rows = _meeting_qualifier(rows, qualifier)
        own = "player_season_id"
    if rows is None:
        return None
    value = (
        rows.filter(**{own: entity_season_id}).values_list("value", flat=True).first()
    )
    if value is None:
        return None

    worse = Q(value__lt=value) if definition.higher_is_better else Q(value__gt=value)
    better = Q(value__gt=value) if definition.higher_is_better else Q(value__lt=value)
    counts = rows.aggregate(
        size=Count("pk"),
        worse=Count("pk", filter=worse),
        better=Count("pk", filter=better),
    )
    size = int(counts["size"])
    percentile = 100.0 if size == 1 else round(counts["worse"] / (size - 1) * 100, 1)
    return Percentile(
        cohort=cohort,
        value=float(value),
        rank=int(counts["better"]) + 1,
        cohort_size=size,
        percentile=percentile,
    )


def team_cohort_median(
    definition: StatDefinition, team_season: TeamSeason, cohort: Cohort
) -> float | None:
    """Return the median of a team stat across ``cohort``, in the stat's own unit.

    The cohort is the one ``stat_percentile`` uses, so a median and a percentile
    bar always describe the same group of teams. Derived stats come from the same
    SQL expressions as the leaderboard. Returns None when the team is not in the
    cohort (an FCS team has no FBS median, an independent no conference median)
    or the cohort has no values. Raises ``InvalidProfileQueryError`` for a stat
    that is not a team stat or a derived stat that cannot be ranked.

    Costs one query (the cohort values); the median is taken in Python because a
    cohort is at most a few hundred teams.
    """
    if definition.entity != StatEntity.TEAM:
        raise InvalidProfileQueryError(f"{definition.key} is not a team stat.")
    if definition.is_derived and not is_rankable(definition.key):
        raise InvalidProfileQueryError(f"{definition.key} cannot be ranked.")
    rows = _team_cohort(definition, team_season, cohort)
    if rows is None:
        return None
    values = [float(v) for v in rows.values_list("value", flat=True) if v is not None]
    if not values:
        return None
    return statistics.median(values)
