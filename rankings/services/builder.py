"""Everything the ranking builder needs besides the form itself.

The builder posts parallel lists of stat keys and weights. This module turns
them into validated rows, groups the stat picker by category, previews a recipe
before it is saved, and saves it. Scoring is the engine's job
(``rankings.services.scoring``); nothing here calls CFBD.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from itertools import groupby
from typing import TYPE_CHECKING

from django.db import transaction

from rankings.models import RankingComponent, RankingConfig
from rankings.services.as_of import split_availability
from rankings.services.compute import resolve_season, score_components
from rankings.services.config_hash import replacing_rows
from rankings.services.formula import DEFAULT_PREFIX
from rankings.services.poll_agreement import PollAgreement, poll_agreement
from rankings.services.scoring import (
    InvalidScoringInputError,
    ScoringComponent,
    ScoringResult,
)
from rankings.services.sensitivity import SensitivityReport, sensitivity_for
from rankings.services.stat_checks import StatInfo
from stats.models import StatCategory, StatDefinition, StatEntity, Team

if TYPE_CHECKING:
    from accounts.models import User

logger = logging.getLogger(__name__)

PREVIEW_SIZE = 25
MAX_COMPONENTS = 15
MAX_WEIGHT = Decimal(100)
MIN_WEIGHT = Decimal("0.0001")
DEFAULT_WEIGHT = Decimal(1)
_WEIGHT_STEP = Decimal("0.0001")


@dataclass(slots=True)
class ComponentRow:
    """One stat row of the builder: the stat, its weight and any problem.

    ``weight`` is None when the text typed could not be read. ``percent`` is
    the row's share of the total weight, filled in by ``add_percents``.
    """

    stat: StatDefinition
    raw_weight: str
    weight: Decimal | None = None
    error: str = ""
    percent: float | None = None


@dataclass(frozen=True, slots=True)
class PickerStat:
    """A stat as the picker lists it."""

    key: str
    label: str
    unit: str
    direction: str
    search_text: str

    @property
    def formula_name(self) -> str:
        """Return the short name a formula can use, such as ``points_per_game``."""
        return self.key.removeprefix(DEFAULT_PREFIX)


@dataclass(frozen=True, slots=True)
class PickerGroup:
    """The picker's stats in one category."""

    category: str
    label: str
    stats: tuple[PickerStat, ...]


@dataclass(frozen=True, slots=True)
class PreviewRow:
    """One line of the live top 25."""

    rank: int
    school: str
    composite: float
    imputed: bool


@dataclass(frozen=True, slots=True)
class StagePreview:
    """One stage of a multi-step ranking and its best teams, for the preview."""

    name: str
    kind: str
    rows: tuple[PreviewRow, ...]


@dataclass(slots=True)
class Preview:
    """What the preview panel shows. ``problem`` replaces the rest when set."""

    problem: str = ""
    season: int | None = None
    team_count: int = 0
    excluded_count: int = 0
    rows: list[PreviewRow] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    # ``(games played, prior-season weight)`` when the recipe blends in last season.
    prior_curve: tuple[tuple[int, float], ...] = ()
    # Multi-step rankings only: every stage's best teams, in stage order.
    stages: list[StagePreview] = field(default_factory=list)
    # Agreement with the newest poll release of the season (#598).
    agreement: tuple[PollAgreement, ...] = ()
    # How much the top 25 moves when each weight is nudged (#597).
    sensitivity: SensitivityReport | None = None


def _parse_weight(raw: str) -> tuple[Decimal | None, str]:
    """Return ``(weight, error)`` for the text typed in a weight box."""
    text = raw.strip()
    try:
        weight = Decimal(text)
    except InvalidOperation:
        return None, "Enter a number."
    if not weight.is_finite():
        return None, "Enter a number."
    if weight < MIN_WEIGHT or weight > MAX_WEIGHT:
        return None, f"Use a weight from {MIN_WEIGHT.normalize():f} to {MAX_WEIGHT}."
    # The column keeps four decimal places, so round rather than reject.
    return weight.quantize(_WEIGHT_STEP), ""


def rankable_stats() -> list[StatDefinition]:
    """Return the active team stats a ranking may use, in picker order."""
    return list(
        StatDefinition.objects.filter(
            entity=StatEntity.TEAM, deprecated=False
        ).order_by("category", "label")
    )


def parse_rows(stat_keys: Sequence[str], weights: Sequence[str]) -> list[ComponentRow]:
    """Turn the posted ``stat`` and ``weight`` lists into rows.

    Keys that are not active team stats and keys listed twice are dropped, and
    a missing weight defaults to 1. Bad weights stay in the row with an error.
    """
    wanted = list(dict.fromkeys(stat_keys))
    known = {
        stat.key: stat
        for stat in StatDefinition.objects.filter(
            key__in=wanted, entity=StatEntity.TEAM, deprecated=False
        )
    }
    posted: dict[str, str] = {}
    for key, weight in zip(stat_keys, weights, strict=False):
        posted.setdefault(key, weight)  # the first row for a stat wins
    rows: list[ComponentRow] = []
    for key in wanted:
        stat = known.get(key)
        if stat is None:
            logger.info("Builder dropped unknown or unrankable stat %r", key)
            continue
        raw = posted.get(key, str(DEFAULT_WEIGHT))
        weight, error = _parse_weight(raw)
        rows.append(ComponentRow(stat, raw, weight, error))
    return rows


def row_errors(rows: Sequence[ComponentRow]) -> list[str]:
    """Return the problems that stop a ranking from being saved or previewed."""
    problems = [f"{row.stat.label}: {row.error}" for row in rows if row.error]
    if not rows:
        problems.append("Add at least one stat.")
    elif len(rows) > MAX_COMPONENTS:
        problems.append(f"Use at most {MAX_COMPONENTS} stats.")
    return problems


def add_percents(rows: Sequence[ComponentRow]) -> None:
    """Fill each readable row's ``percent`` with its share of the total weight."""
    total = sum((row.weight for row in rows if row.weight is not None), Decimal(0))
    for row in rows:
        if row.weight is not None and total > 0:
            row.percent = float(row.weight / total * 100)
        else:
            row.percent = None


def picker_groups(exclude: Sequence[str] = ()) -> list[PickerGroup]:
    """Return the stat picker's categories, leaving out the keys in ``exclude``."""
    skip = set(exclude)
    labels = dict(StatCategory.choices)
    groups: list[PickerGroup] = []
    stats = [stat for stat in rankable_stats() if stat.key not in skip]
    for category, members in groupby(stats, key=lambda stat: stat.category):
        items = tuple(
            PickerStat(
                key=stat.key,
                label=stat.label,
                unit=stat.get_unit_display(),
                direction="Higher is better"
                if stat.higher_is_better
                else "Lower is better",
                search_text=f"{stat.label} {stat.short_label} {stat.key}".lower(),
            )
            for stat in members
        )
        groups.append(PickerGroup(category, str(labels.get(category, category)), items))
    return groups


def build_preview(
    config: RankingConfig, rows: Sequence[ComponentRow], *, limit: int = PREVIEW_SIZE
) -> Preview:
    """Score the unsaved recipe and return its top ``limit`` teams.

    ``config`` carries the options and cohort and need not be saved. Nothing is
    cached: every recipe is new, and the data are one query.
    """
    problems = row_errors(rows)
    if problems:
        return Preview(problem=problems[0])
    components = [
        ScoringComponent(row.stat.key, row.weight, row.stat.higher_is_better)
        for row in rows
        if row.weight is not None
    ]
    info = {
        row.stat.key: StatInfo(
            row.stat.key, row.stat.higher_is_better, row.stat.label, row.stat.family
        )
        for row in rows
    }
    season = resolve_season(config)
    left_out: list[str] = []
    if config.needs_game_level:
        # Stats with no game-by-game source cannot follow a game filter or
        # recency weighting; they are left out and the other weights rescaled,
        # as on the saved ranking.
        usable, unavailable = split_availability(
            [c.key for c in components], filtered=config.has_game_filter
        )
        components = [c for c in components if c.key in usable]
        left_out = [info[key].label for key in unavailable]
        if not components:
            return Preview(
                problem="None of these stats can be built from game box scores, "
                "so the game filters leave nothing to rank."
            )
    try:
        result = score_components(config, season, components, info)
    except InvalidScoringInputError as error:
        return Preview(problem=str(error))
    preview = to_preview(result, season, limit)
    preview.agreement = poll_agreement(result, season)
    preview.sensitivity = sensitivity_for(config, components, info)
    if left_out:
        preview.warnings.append(
            "Left out (no game-by-game source for the game filters): "
            + ", ".join(left_out)
            + "."
        )
    return preview


def to_preview(result: ScoringResult, season: int, limit: int) -> Preview:
    """Attach team names to the engine's top ``limit`` scores."""
    top = result.scores[:limit]
    schools = dict(
        Team.objects.filter(pk__in=[score.team_id for score in top]).values_list(
            "pk", "school"
        )
    )
    return Preview(
        season=season,
        team_count=len(result.scores),
        excluded_count=len(result.excluded),
        rows=[
            PreviewRow(
                rank=score.rank,
                school=schools.get(score.team_id, "Unknown team"),
                composite=score.composite,
                imputed=bool(score.imputed),
            )
            for score in top
        ],
        warnings=[warning.message for warning in result.stat_warnings],
    )


@transaction.atomic
def save_ranking(
    config: RankingConfig, owner: User, rows: Sequence[ComponentRow]
) -> RankingConfig:
    """Save ``config`` and replace its components with ``rows``.

    A new ranking is owned by ``owner``; an existing one keeps its owner. The
    config is saved again after the components so ``config_hash`` covers them.
    """
    if config._state.adding:
        config.owner = owner
    config.save()
    with replacing_rows():
        config.components.all().delete()
    RankingComponent.objects.bulk_create(
        RankingComponent(config=config, stat=row.stat, weight=row.weight)
        for row in rows
        if row.weight is not None
    )
    config.save()
    logger.info("Saved ranking %s with %d components", config.pk, len(rows))
    return config
