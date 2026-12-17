"""What one stat looks like before you use it in a ranking (#601).

For a season, cohort and optional as-of week the explorer reports: how many
teams have a value, the best and worst teams, the distribution, which other
stats move with it, and how well its order agrees with the polls. It reads the
same team-by-stat matrix the rankings score, and the correlation numbers use the
same Pearson helper as the stat warnings (``rankings.services.stat_checks``).
Page requests read only the local warehouse; no CFBD calls. Results are cached
for a few minutes, keyed by the latest sync run, so a new sync shows at once.
"""

import logging
import statistics
from dataclasses import dataclass
from typing import Any

from django.core.cache import cache

from rankings.models.ranking_config import Cohort, RankingConfig
from rankings.services.as_of import (
    build_as_of_matrix,
    cutoff_for_week,
    split_availability,
)
from rankings.services.builder import rankable_stats
from rankings.services.compare import rank_correlation
from rankings.services.compute import build_matrix, latest_sync_run_id
from rankings.services.poll_agreement import poll_ranks
from rankings.services.ranking_results import POLL_ORDER, PollWeek, poll_weeks
from rankings.services.stat_checks import MIN_CORRELATION_TEAMS, pearson
from stats.models import (
    Classification,
    PollType,
    SeasonType,
    StatDefinition,
    StatEntity,
    Team,
    TeamSeason,
)
from stats.services.season import current_season

logger = logging.getLogger(__name__)

CACHE_SECONDS = 5 * 60
CACHE_VERSION = 1
LIST_SIZE = 10
BIN_COUNT = 10
CORRELATION_LIST_SIZE = 5
COHORTS = {Cohort.FBS.value: "FBS", Cohort.FBS_FCS.value: "FBS and FCS"}


@dataclass(frozen=True, slots=True)
class TeamValue:
    """One team's place and value for the stat (rank 1 is best)."""

    rank: int
    team: str
    value: float


@dataclass(frozen=True, slots=True)
class Bin:
    """One bar of the distribution."""

    label: str
    count: int


@dataclass(frozen=True, slots=True)
class StatCorrelation:
    """How strongly another stat moves with this one over the teams that have both."""

    key: str
    label: str
    r: float
    teams: int


@dataclass(frozen=True, slots=True)
class PollCorrelation:
    """Agreement of this stat's order with one poll (1 means the same order)."""

    poll: str
    spearman: float | None
    teams: int


@dataclass(frozen=True, slots=True)
class StatExplorer:
    """Everything the stat page shows. ``problem`` replaces the rest when set."""

    key: str
    label: str
    unit: str
    higher_is_better: bool
    season: int
    cohort: str
    week: int | None
    problem: str = ""
    with_value: int = 0
    cohort_size: int = 0
    low: float | None = None
    high: float | None = None
    median: float | None = None
    mean: float | None = None
    best: tuple[TeamValue, ...] = ()
    worst: tuple[TeamValue, ...] = ()
    bins: tuple[Bin, ...] = ()
    positive: tuple[StatCorrelation, ...] = ()
    negative: tuple[StatCorrelation, ...] = ()
    polls: tuple[PollCorrelation, ...] = ()
    poll_label: str = ""

    @property
    def coverage(self) -> float | None:
        """Return the share of the cohort with a value, or None for an empty cohort."""
        return self.with_value / self.cohort_size if self.cohort_size else None


def _draft_config(season: int, cohort: str) -> RankingConfig:
    """Return an unsaved config that only carries the season and cohort."""
    return RankingConfig(season_id=season, cohort=cohort)


def _poll_week_for(season: int, week: int | None) -> PollWeek | None:
    """Return the poll release to compare with: the as-of week's, else the latest."""
    weeks = poll_weeks(season)
    if not weeks:
        return None
    if week is None:
        return weeks[-1]
    regular = [w for w in weeks if w.season_type == SeasonType.REGULAR]
    earlier = [w for w in regular if w.week <= week]
    return earlier[-1] if earlier else None


def _histogram(values: list[float]) -> tuple[Bin, ...]:
    """Return equal-width bins over ``values`` (one bin when they are all equal)."""
    low, high = min(values), max(values)
    if low == high:
        return (Bin(f"{low:g}", len(values)),)
    width = (high - low) / BIN_COUNT
    counts = [0] * BIN_COUNT
    for value in values:
        counts[min(int((value - low) / width), BIN_COUNT - 1)] += 1
    return tuple(
        Bin(f"{low + i * width:.4g} to {low + (i + 1) * width:.4g}", count)
        for i, count in enumerate(counts)
    )


def _correlations(
    key: str,
    values: dict[int, float],
    matrix: dict[int, dict[str, float | None]],
    labels: dict[str, str],
) -> tuple[list[StatCorrelation], list[StatCorrelation]]:
    """Return the strongest positive and negative correlations with other stats."""
    found: list[StatCorrelation] = []
    for other, label in labels.items():
        if other == key:
            continue
        shared = [
            (values[team], row[other])
            for team, row in matrix.items()
            if team in values and row.get(other) is not None
        ]
        if len(shared) < MIN_CORRELATION_TEAMS:
            continue
        xs = [pair[0] for pair in shared]
        ys = [float(pair[1]) for pair in shared if pair[1] is not None]
        r = pearson(xs, ys)
        if r is not None:
            found.append(StatCorrelation(other, label, r, len(shared)))
    found.sort(key=lambda c: -c.r)
    positive = [c for c in found if c.r > 0][:CORRELATION_LIST_SIZE]
    negative = sorted((c for c in found if c.r < 0), key=lambda c: c.r)[
        :CORRELATION_LIST_SIZE
    ]
    return positive, negative


def explore_stat(
    key: str, season: int | None = None, cohort: str = "fbs", week: int | None = None
) -> StatExplorer | None:
    """Return the explorer for the team stat ``key``, or None if it is not rankable.

    ``season`` defaults to the current season; ``week`` ranks the teams as of
    that regular-season week from box scores (game-level stats only).
    """
    stat = StatDefinition.objects.filter(
        key=key, entity=StatEntity.TEAM, deprecated=False
    ).first()
    if stat is None:
        return None
    year = season if season is not None else current_season()
    cohort = cohort if cohort in COHORTS else Cohort.FBS.value
    cache_key = (
        f"stat-explorer:v{CACHE_VERSION}:{key}:{year}:{cohort}:{week}"
        f":{latest_sync_run_id(year)}"
    )
    hit = cache.get(cache_key)
    if isinstance(hit, StatExplorer):
        return hit
    page = _build(stat, year, cohort, week)
    cache.set(cache_key, page, CACHE_SECONDS)
    return page


def _build(
    stat: StatDefinition, season: int, cohort: str, week: int | None
) -> StatExplorer:
    """Compute the explorer page (uncached)."""
    base: dict[str, Any] = {
        "key": stat.key,
        "label": stat.label,
        "unit": stat.get_unit_display(),
        "higher_is_better": stat.higher_is_better,
        "season": season,
        "cohort": cohort,
        "week": week,
    }
    config = _draft_config(season, cohort)
    labels = {s.key: s.label for s in rankable_stats()}
    keys = list(labels)
    if week is not None:
        cutoff = cutoff_for_week(season, SeasonType.REGULAR, week)
        if cutoff is None:
            return StatExplorer(**base, problem=f"No games are dated in week {week}.")
        usable, _ = split_availability(keys)
        if stat.key not in usable:
            return StatExplorer(
                **base,
                problem="This stat has no game-by-game source, so it cannot be shown as of a week.",
            )
        keys = usable
        labels = {k: labels[k] for k in keys}
        matrix, _games = build_as_of_matrix(config, season, keys, cutoff)
    else:
        matrix = build_matrix(config, season, keys)
    values = {
        team: float(value)
        for team, row in matrix.items()
        if (value := row.get(stat.key)) is not None
    }
    size = TeamSeason.objects.filter(
        season_id=season,
        classification__in=_classes(cohort),
    ).count()
    if not values:
        return StatExplorer(
            **base,
            cohort_size=size,
            problem="No team has a value for this stat in this season and cohort.",
        )
    ordered = sorted(values, key=lambda t: values[t], reverse=stat.higher_is_better)
    ranks = {team: place for place, team in enumerate(ordered, start=1)}
    names = dict(
        Team.objects.filter(
            pk__in=ordered[:LIST_SIZE] + ordered[-LIST_SIZE:]
        ).values_list("pk", "school")
    )

    def _row(team: int) -> TeamValue:
        """Return one team's row."""
        return TeamValue(ranks[team], names.get(team, "Unknown team"), values[team])

    positive, negative = _correlations(stat.key, values, matrix, labels)
    polls: list[PollCorrelation] = []
    poll_week = _poll_week_for(season, week)
    if poll_week is not None:
        by_poll = poll_ranks(season, poll_week)
        for poll_type in POLL_ORDER:
            if poll_type in by_poll:
                result = rank_correlation(ranks, by_poll[poll_type])
                polls.append(
                    PollCorrelation(
                        str(PollType(poll_type).label), result.spearman, result.overlap
                    )
                )
    return StatExplorer(
        **base,
        with_value=len(values),
        cohort_size=max(size, len(values)),
        low=min(values.values()),
        high=max(values.values()),
        median=statistics.median(values.values()),
        mean=statistics.fmean(values.values()),
        best=tuple(_row(t) for t in ordered[:LIST_SIZE]),
        worst=tuple(_row(t) for t in reversed(ordered[-LIST_SIZE:])),
        bins=_histogram(list(values.values())),
        positive=tuple(positive),
        negative=tuple(negative),
        polls=tuple(polls),
        poll_label=poll_week.label if poll_week else "",
    )


def _classes(cohort: str) -> list[str]:
    """Return the team classifications the cohort covers."""
    classes = [Classification.FBS]
    if cohort == Cohort.FBS_FCS.value:
        classes.append(Classification.FCS)
    return classes
