"""Everything the game-points builder needs besides the form itself.

The builder posts parallel lists, one entry per rule, with every list present
for every rule (fields a kind does not use are posted empty). This module turns
them into validated rows, previews a scheme before it is saved, and saves it.
Scoring is ``rankings.services.game_points``; nothing here calls CFBD.
"""

import logging
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING

from django.db import transaction
from django.http import QueryDict

from rankings.models import Comparison, PointsRule, RankingConfig, RuleKind
from rankings.models.points_rule import (
    MAX_RULE_POINTS,
    OPPONENT_COMPARISONS,
    THRESHOLD_COMPARISONS,
)
from rankings.services.as_of import game_level_keys
from rankings.services.builder import PREVIEW_SIZE, Preview, PreviewRow
from rankings.services.compute import resolve_season
from rankings.services.game_points import RuleSpec, score_rules
from rankings.services.rule_conditions import RuleConditions
from rankings.services.rule_inputs import (
    CONDITION_FIELDS,
    condition_inputs,
    parse_conditions,
)
from stats.models import Conference, StatDefinition, StatEntity, Team

if TYPE_CHECKING:
    from accounts.models import User

logger = logging.getLogger(__name__)

MAX_RULES = 20
# Bound on a stat level or margin: far beyond any real box score.
MAX_LEVEL = 100_000.0
_POINTS_STEP = Decimal("0.01")

# The posted lists, in one place so the view and template agree.
FIELDS = (
    "rule_kind",
    "rule_stat",
    "rule_comparison",
    "rule_threshold",
    "rule_min",
    "rule_max",
    "rule_points",
    *CONDITION_FIELDS,
)


@dataclass(slots=True)
class RuleRow:
    """One rule as typed: raw text for the boxes, parsed values, and any problem."""

    kind: str
    stat: StatDefinition | None = None
    comparison: str = ""
    raw_threshold: str = ""
    raw_min: str = ""
    raw_max: str = ""
    raw_points: str = ""
    threshold: float | None = None
    margin_min: float | None = None
    margin_max: float | None = None
    points: Decimal | None = None
    error: str = ""
    # Text of the tier and condition boxes, by field name, and what they parse to.
    boxes: dict[str, str] = field(
        default_factory=lambda: condition_inputs(None, RuleConditions())
    )
    tier: int | None = None
    conditions: RuleConditions = field(default_factory=RuleConditions)

    @property
    def kind_label(self) -> str:
        """Return the kind in words, for the row's heading."""
        return str(RuleKind(self.kind).label)

    @property
    def is_stat_rule(self) -> bool:
        """Return whether the rule looks at a stat."""
        return self.kind in (RuleKind.STAT_THRESHOLD, RuleKind.STAT_VS_OPPONENT)

    @property
    def extras(self) -> list[str]:
        """Return the tier and conditions in words, for the closed section."""
        words = self.conditions.phrases()
        return words if self.tier is None else [f"Tier {self.tier}", *words]

    @property
    def comparisons(self) -> tuple[Comparison, ...]:
        """Return the comparisons this kind of rule offers."""
        if self.kind == RuleKind.STAT_THRESHOLD:
            return THRESHOLD_COMPARISONS
        if self.kind == RuleKind.STAT_VS_OPPONENT:
            return OPPONENT_COMPARISONS
        return ()


def game_stats() -> list[StatDefinition]:
    """Return the active team stats that box scores store, in label order."""
    return list(
        StatDefinition.objects.filter(
            entity=StatEntity.TEAM, deprecated=False, key__in=game_level_keys()
        ).order_by("label")
    )


def named_conferences() -> dict[int, str]:
    """Return ``{primary key: name}`` of the conferences a rule may name."""
    return dict(
        Conference.objects.exclude(name__icontains="independent")
        .order_by("name")
        .values_list("pk", "name")
    )


def new_row(kind: str) -> RuleRow | None:
    """Return a blank row of ``kind``, or None when ``kind`` is unknown."""
    if kind not in RuleKind.values:
        return None
    row = RuleRow(kind=kind)
    if kind == RuleKind.STAT_THRESHOLD:
        row.comparison = Comparison.AT_LEAST
    elif kind == RuleKind.STAT_VS_OPPONENT:
        row.comparison = Comparison.MORE
    return row


def _number(text: str, label: str) -> tuple[float | None, str]:
    """Return ``(value, error)`` for a number typed in a box (blank is None, no error)."""
    text = text.strip()
    if not text:
        return None, ""
    try:
        value = float(text)
    except ValueError:
        return None, f"{label}: enter a number."
    if not math.isfinite(value) or abs(value) > MAX_LEVEL:
        return None, f"{label}: use a number between -{MAX_LEVEL:g} and {MAX_LEVEL:g}."
    return value, ""


def _points(text: str, *, allow_zero: bool = False) -> tuple[Decimal | None, str]:
    """Return ``(points, error)``: at most 1000 either way.

    Zero is allowed only in a tier, where it stops the rules after it.
    """
    try:
        points = Decimal(text.strip())
    except InvalidOperation:
        return None, "Enter the points as a number, such as 3 or -2.5."
    if (
        not points.is_finite()
        or (points == 0 and not allow_zero)
        or abs(points) > MAX_RULE_POINTS
    ):
        return (
            None,
            f"Points must be between -{MAX_RULE_POINTS} and {MAX_RULE_POINTS}, not 0.",
        )
    return points.quantize(_POINTS_STEP), ""


def _fill(row: RuleRow, conferences: Mapping[int, str]) -> None:
    """Parse a row's boxes into values and set ``error`` to the problems."""
    row.tier, row.conditions, problems = parse_conditions(
        row.boxes, row.kind, conferences
    )
    row.points, error = _points(row.raw_points, allow_zero=row.tier is not None)
    if error:
        problems.append(error)
    if row.is_stat_rule and row.stat is None:
        problems.append("Choose a stat.")
    if row.kind == RuleKind.STAT_THRESHOLD:
        row.threshold, error = _number(row.raw_threshold, "Level")
        if error or row.threshold is None:
            problems.append(error or "Level: enter a number.")
    if row.kind == RuleKind.MARGIN_BAND:
        row.margin_min, error = _number(row.raw_min, "From")
        if error:
            problems.append(error)
        row.margin_max, error = _number(row.raw_max, "Up to")
        if error:
            problems.append(error)
        if not error and row.margin_min is None and row.margin_max is None:
            problems.append("Give a lower limit, an upper limit or both.")
        elif (
            row.margin_min is not None
            and row.margin_max is not None
            and row.margin_min >= row.margin_max
        ):
            problems.append("The upper limit must be above the lower one.")
    row.error = " ".join(problems)


def parse_rule_rows(data: QueryDict | Mapping[str, Sequence[str]]) -> list[RuleRow]:
    """Turn the posted parallel lists into rows, dropping unknown kinds and stats.

    A list shorter than the others is read as blank for the missing rows, so a
    hand-made post cannot misalign the rest.
    """
    get: Callable[[str], list[str]] = (
        data.getlist
        if isinstance(data, QueryDict)
        else lambda name: list(data.get(name, ()))
    )
    lists = {name: get(name) for name in FIELDS}
    stats = {stat.key: stat for stat in game_stats()}
    conferences = named_conferences()
    rows: list[RuleRow] = []
    for index, kind in enumerate(lists["rule_kind"]):
        if kind not in RuleKind.values:
            logger.info("Game-points builder dropped unknown rule kind %r", kind)
            continue

        def cell(name: str, index: int = index) -> str:
            """Return the posted text for this rule, blank if the list is short."""
            values = lists[name]
            return str(values[index]) if index < len(values) else ""

        row = RuleRow(
            kind=kind,
            stat=stats.get(cell("rule_stat")),
            comparison=cell("rule_comparison"),
            raw_threshold=cell("rule_threshold"),
            raw_min=cell("rule_min"),
            raw_max=cell("rule_max"),
            raw_points=cell("rule_points"),
            boxes={name: cell(name) for name in CONDITION_FIELDS},
        )
        if row.comparison not in {c.value for c in row.comparisons}:
            row.comparison = row.comparisons[0].value if row.comparisons else ""
        _fill(row, conferences)
        rows.append(row)
    return rows


def row_errors(rows: Sequence[RuleRow]) -> list[str]:
    """Return the problems that stop a scheme from being saved or previewed."""
    problems = [
        f"Rule {number}: {row.error}"
        for number, row in enumerate(rows, start=1)
        if row.error
    ]
    if not rows:
        problems.append("Add at least one rule.")
    elif len(rows) > MAX_RULES:
        problems.append(f"Use at most {MAX_RULES} rules.")
    return problems


def row_specs(rows: Sequence[RuleRow]) -> list[RuleSpec]:
    """Return the engine's form of valid ``rows`` (call after ``row_errors``)."""
    return [
        RuleSpec(
            kind=row.kind,
            points=float(row.points),
            stat_key=row.stat.key if row.stat else "",
            stat_label=row.stat.label if row.stat else "",
            comparison=row.comparison,
            threshold=row.threshold,
            margin_min=row.margin_min,
            margin_max=row.margin_max,
            tier=row.tier,
            conditions=row.conditions,
        )
        for row in rows
        if row.points is not None
    ]


def build_points_preview(
    config: RankingConfig, rows: Sequence[RuleRow], *, limit: int = PREVIEW_SIZE
) -> Preview:
    """Score the unsaved scheme on the season so far and return its top ``limit``.

    ``config`` carries the cohort, season and aggregation and need not be saved.
    """
    problems = row_errors(rows)
    if problems:
        return Preview(problem=problems[0])
    season = resolve_season(config)
    result, _games = score_rules(config, season, row_specs(rows))
    top = result.scores[:limit]
    schools = dict(
        Team.objects.filter(pk__in=[s.team_id for s in top]).values_list("pk", "school")
    )
    return Preview(
        season=season,
        team_count=len(result.scores),
        rows=[
            PreviewRow(
                rank=score.rank,
                school=schools.get(score.team_id, "Unknown team"),
                composite=score.composite,
                imputed=False,
            )
            for score in top
        ],
    )


@transaction.atomic
def save_points_ranking(
    config: RankingConfig, owner: User, rows: Sequence[RuleRow]
) -> RankingConfig:
    """Save ``config`` and replace its rules with ``rows``.

    A new ranking is owned by ``owner``; an existing one keeps its owner. The
    config is saved again after the rules so ``config_hash`` covers them.
    """
    if config._state.adding:
        config.owner = owner
    config.save()
    config.points_rules.all().delete()
    PointsRule.objects.bulk_create(
        PointsRule(
            config=config,
            position=position,
            kind=row.kind,
            stat=row.stat,
            comparison=row.comparison,
            threshold=row.threshold,
            margin_min=row.margin_min,
            margin_max=row.margin_max,
            tier=row.tier,
            result=row.conditions.result,
            opponent_winning_record=row.conditions.winning_record,
            opponent_group=row.conditions.group,
            opponent_conference_id=row.conditions.conference,
            opponent_level=row.conditions.level,
            opponent_poll=row.conditions.poll,
            opponent_rank=row.conditions.rank,
            opponent_strength=row.conditions.strength,
            opponent_strength_level=row.conditions.strength_level,
            venue=row.conditions.venue,
            close_loss_margin=row.conditions.close_loss,
            points=row.points,
        )
        for position, row in enumerate(rows)
        if row.points is not None
    )
    config.save()
    logger.info("Saved game-points ranking %s with %d rules", config.pk, len(rows))
    return config
