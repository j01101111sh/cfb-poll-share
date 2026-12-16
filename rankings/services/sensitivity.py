"""How stable a weighted ranking's order is when each weight is nudged (#597).

Every stat's weight is scaled down and up by ``NUDGE`` (25%) in turn, the teams
are scored again on the same stat matrix, and each top-25 team's place is
compared with its place in the unchanged ranking. That is ``2 x stats`` scorings
of one matrix, which is built once, so the cost is a few milliseconds of Python
per stat and a single set of warehouse reads. No CFBD calls.

A team is **Stable** when no nudge moves it more than ``STABLE_PLACES`` places
and **Fragile** when one moves it more than ``MODERATE_PLACES``; in between it
is **Moderate**. Teams entering or leaving the top 25 count as movement of the
places they would have had to cross, so a team that falls out is measured by its
new rank.
"""

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from rankings.models.ranking_config import (
    MissingPolicy,
    Normalization,
    RankingConfig,
)
from rankings.services.as_of import build_as_of_matrix, split_availability
from rankings.services.compute import build_matrix, resolve_season
from rankings.services.scoring import ScoringComponent, ScoringOptions, score_teams
from rankings.services.stat_checks import StatInfo
from stats.models import Team

logger = logging.getLogger(__name__)

NUDGE = 0.25
TOP_N = 25
STABLE_PLACES = 1
MODERATE_PLACES = 3
# Most teams listed; the full top 25 is the point, so this is the same.
LIST_SIZE = TOP_N


class Stability(StrEnum):
    """How much a team's place depends on the weights."""

    STABLE = "Stable"
    MODERATE = "Moderate"
    FRAGILE = "Fragile"


@dataclass(frozen=True, slots=True)
class TeamStability:
    """One top-25 team: its place, the worst shift any nudge causes, and why.

    ``driver`` is the label of the stat whose nudge moves the team most, and
    ``direction`` is ``"up"`` or ``"down"`` for that nudge (empty if none moved it).
    """

    team: str
    rank: int
    max_shift: int
    label: Stability
    driver: str
    direction: str


@dataclass(frozen=True, slots=True)
class StatSensitivity:
    """What nudging one stat's weight does to the top 25."""

    key: str
    label: str
    weight_percent: float
    teams_moved: int
    max_shift: int
    top_changes: int


@dataclass(frozen=True, slots=True)
class SensitivityReport:
    """The whole report: per-team stability and per-stat influence."""

    season: int
    nudge_percent: int
    teams: tuple[TeamStability, ...]
    stats: tuple[StatSensitivity, ...]

    @property
    def summary(self) -> dict[str, int]:
        """Return how many top-25 teams fall in each stability class."""
        counts = {label.value: 0 for label in Stability}
        for team in self.teams:
            counts[team.label.value] += 1
        return counts


def classify(max_shift: int) -> Stability:
    """Return the stability class for the largest shift any nudge causes."""
    if max_shift <= STABLE_PLACES:
        return Stability.STABLE
    if max_shift <= MODERATE_PLACES:
        return Stability.MODERATE
    return Stability.FRAGILE


def _nudged(
    components: Sequence[ScoringComponent], index: int, factor: float
) -> list[ScoringComponent]:
    """Return ``components`` with one weight scaled by ``factor``."""
    return [
        ScoringComponent(
            c.key, Decimal(str(float(c.weight) * factor)), c.higher_is_better
        )
        if i == index
        else c
        for i, c in enumerate(components)
    ]


def _ranks(
    matrix: Mapping[int, Mapping[str, float | None]],
    components: Sequence[ScoringComponent],
    options: ScoringOptions,
) -> dict[int, int]:
    """Score ``matrix`` and return ``{team id: rank}``."""
    result = score_teams(matrix, components, options)
    return {score.team_id: score.rank for score in result.scores}


def analyse(
    matrix: Mapping[int, Mapping[str, float | None]],
    components: Sequence[ScoringComponent],
    labels: Mapping[str, str],
    options: ScoringOptions,
    season: int,
    names: Mapping[int, str],
) -> SensitivityReport:
    """Nudge each weight down and up and report how the top 25 moves.

    ``matrix`` and ``components`` are what the ranking itself is scored from.
    """
    base = _ranks(matrix, components, options)
    top = sorted(
        (team for team, rank in base.items() if rank <= TOP_N),
        key=lambda team: base[team],
    )
    total = sum(float(c.weight) for c in components)
    worst: dict[int, tuple[int, str, str]] = dict.fromkeys(top, (0, "", ""))
    stats: list[StatSensitivity] = []
    for index, component in enumerate(components):
        moved: set[int] = set()
        biggest = 0
        top_changes = 0
        for factor, direction in ((1 - NUDGE, "down"), (1 + NUDGE, "up")):
            ranks = _ranks(matrix, _nudged(components, index, factor), options)
            for team in top:
                # A team the nudge leaves out of the cohort entirely cannot happen
                # (weights stay positive), but guard rather than crash.
                shift = abs(ranks.get(team, base[team]) - base[team])
                if shift:
                    moved.add(team)
                biggest = max(biggest, shift)
                if shift > worst[team][0]:
                    worst[team] = (shift, labels[component.key], direction)
            top_changes += sum(
                1
                for team, rank in ranks.items()
                if rank <= TOP_N and base[team] > TOP_N
            )
        stats.append(
            StatSensitivity(
                key=component.key,
                label=labels[component.key],
                weight_percent=float(component.weight) / total * 100 if total else 0,
                teams_moved=len(moved),
                max_shift=biggest,
                top_changes=top_changes,
            )
        )
    teams = tuple(
        TeamStability(
            team=names.get(team, "Unknown team"),
            rank=base[team],
            max_shift=worst[team][0],
            label=classify(worst[team][0]),
            driver=worst[team][1],
            direction=worst[team][2],
        )
        for team in top
    )
    stats.sort(key=lambda s: (-s.teams_moved, -s.max_shift, s.label))
    return SensitivityReport(season, int(NUDGE * 100), teams, tuple(stats))


def sensitivity_for(
    config: RankingConfig,
    components: Sequence[ScoringComponent],
    info: Mapping[str, StatInfo],
) -> SensitivityReport | None:
    """Return the report for a weighted recipe, or None if nothing can be scored.

    ``config`` may be unsaved. With a game filter or recency weighting the
    matrix comes from box scores season to date, as the ranking itself does, and
    stats with no game-level source are left out.
    """
    season = resolve_season(config)
    usable = list(components)
    if config.needs_game_level:
        keys, _ = split_availability(
            [c.key for c in usable], filtered=config.has_game_filter
        )
        usable = [c for c in usable if c.key in keys]
    if not usable:
        return None
    keys = [c.key for c in usable]
    if config.needs_game_level:
        matrix, _ = build_as_of_matrix(config, season, keys, None)
    else:
        matrix = build_matrix(config, season, keys)
    options = ScoringOptions(
        normalization=Normalization(config.normalization),
        missing_policy=MissingPolicy(config.missing_policy),
    )
    base = _ranks(matrix, usable, options)
    top_ids = [team for team, rank in base.items() if rank <= TOP_N]
    names = dict(Team.objects.filter(pk__in=top_ids).values_list("pk", "school"))
    labels = {key: info[key].label if key in info else key for key in keys}
    return analyse(matrix, usable, labels, options, season, names)
