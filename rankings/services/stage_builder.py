"""Everything the multi-step builder needs besides the form itself.

The builder posts parallel lists: one entry per stage (``stage_kind``,
``stage_name``, ``stage_formula``) and one per term (``term_stage``,
``term_ref``, ``term_weight``). This module turns them into rows, edits the
rows when a stage or term is added or removed, validates the graph, previews it
before it is saved, and saves it. Scoring is ``rankings.services.stages``;
nothing here calls CFBD.
"""

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING

from django.db import transaction
from django.http import QueryDict

from rankings.models import RankingConfig, RankingStage, StageTerm
from rankings.services.builder import (
    DEFAULT_WEIGHT,
    PREVIEW_SIZE,
    Preview,
    PreviewRow,
    StagePreview,
    _parse_weight,
    rankable_stats,
    to_preview,
)
from rankings.services.compute import resolve_season, score_stage_specs
from rankings.services.formula import FormulaError
from rankings.services.formula_builder import validate_formula
from rankings.services.scoring import ScoringComponent
from rankings.services.stages import (
    KIND_COMBINE,
    KIND_FORMULA,
    KIND_STATS,
    MAX_STAGES,
    StageSpec,
    validate_graph,
)
from stats.models import StatDefinition, Team

if TYPE_CHECKING:
    from accounts.models import User

logger = logging.getLogger(__name__)

MAX_TERMS = 15
STAGE_KINDS = (KIND_STATS, KIND_FORMULA, KIND_COMBINE)
KIND_LABELS = {
    KIND_STATS: "Weighted stats",
    KIND_FORMULA: "Formula",
    KIND_COMBINE: "Combine earlier stages",
}
STAGE_FIELDS = ("stage_kind", "stage_name", "stage_formula")
TERM_FIELDS = ("term_stage", "term_ref", "term_weight")


@dataclass(slots=True)
class TermRow:
    """One term as typed: a stat key (stats stage) or an earlier stage's index."""

    ref: str = ""
    raw_weight: str = str(DEFAULT_WEIGHT)
    weight: Decimal | None = None
    error: str = ""


@dataclass(slots=True)
class StageRow:
    """One stage as typed, with its terms and the first problem found."""

    kind: str
    name: str = ""
    formula: str = ""
    terms: list[TermRow] = field(default_factory=list)
    error: str = ""

    @property
    def kind_label(self) -> str:
        """Return the kind in words."""
        return KIND_LABELS[self.kind]


def new_stage(kind: str, number: int) -> StageRow | None:
    """Return a blank stage of ``kind`` named for its place, or None if unknown."""
    if kind not in STAGE_KINDS:
        return None
    row = StageRow(kind=kind, name=f"Stage {number}")
    if kind != KIND_FORMULA:
        row.terms.append(TermRow())
    return row


def add_term(rows: list[StageRow], stage: int) -> None:
    """Add a blank term to stage ``stage`` (ignored for a formula stage or at the limit)."""
    if (
        0 <= stage < len(rows)
        and rows[stage].kind != KIND_FORMULA
        and len(rows[stage].terms) < MAX_TERMS
    ):
        rows[stage].terms.append(TermRow())


def remove_term(rows: list[StageRow], stage: int, term: int) -> None:
    """Remove term ``term`` of stage ``stage`` if both exist."""
    if 0 <= stage < len(rows) and 0 <= term < len(rows[stage].terms):
        del rows[stage].terms[term]


def remove_stage(rows: list[StageRow], stage: int) -> None:
    """Remove stage ``stage`` and keep the rest consistent.

    Terms that read the removed stage are dropped, and terms that read a later
    stage are renumbered, so no input ever points at the wrong stage.
    """
    if not 0 <= stage < len(rows):
        return
    del rows[stage]
    for row in rows:
        if row.kind != KIND_COMBINE:
            continue
        kept: list[TermRow] = []
        for term in row.terms:
            if term.ref.isdigit() and int(term.ref) == stage:
                continue
            if term.ref.isdigit() and int(term.ref) > stage:
                term.ref = str(int(term.ref) - 1)
            kept.append(term)
        row.terms = kept


def parse_stage_rows(data: QueryDict | Mapping[str, Sequence[str]]) -> list[StageRow]:
    """Turn the posted parallel lists into stage rows.

    Unknown kinds are dropped (with their terms), a list shorter than the others
    reads as blank, and a term for a stage that does not exist is ignored, so a
    hand-made post cannot misalign the rest.
    """
    get = (
        data.getlist
        if isinstance(data, QueryDict)
        else lambda name: list(data.get(name, ()))
    )
    stage_lists = {name: get(name) for name in STAGE_FIELDS}
    term_lists = {name: get(name) for name in TERM_FIELDS}

    def cell(lists: dict[str, list[str]], name: str, index: int) -> str:
        """Return the posted text at ``index``, blank if the list is short."""
        values = lists[name]
        return values[index] if index < len(values) else ""

    rows: list[StageRow] = []
    posted_to_row: dict[int, int] = {}
    for index, kind in enumerate(stage_lists["stage_kind"]):
        if kind not in STAGE_KINDS or len(rows) >= MAX_STAGES:
            logger.info("Stage builder dropped stage of kind %r", kind)
            continue
        posted_to_row[index] = len(rows)
        rows.append(
            StageRow(
                kind=kind,
                name=cell(stage_lists, "stage_name", index).strip(),
                formula=cell(stage_lists, "stage_formula", index).strip(),
            )
        )
    for index, owner in enumerate(term_lists["term_stage"]):
        row = (
            rows[posted_to_row[int(owner)]]
            if owner.isdigit() and int(owner) in posted_to_row
            else None
        )
        if row is None or row.kind == KIND_FORMULA or len(row.terms) >= MAX_TERMS:
            continue
        ref = cell(term_lists, "term_ref", index).strip()
        if row.kind == KIND_COMBINE and ref.isdigit():
            # Refs are posted as stage numbers; rows may have been dropped.
            ref = str(posted_to_row.get(int(ref), -1))
        row.terms.append(
            TermRow(ref=ref, raw_weight=cell(term_lists, "term_weight", index))
        )
    return rows


def _build_spec(
    row: StageRow,
    stats: Mapping[str, StatDefinition],
    index: int,
) -> StageSpec | None:
    """Return the engine's form of ``row``, or None after setting its errors."""
    problems: list[str] = []
    if not row.name:
        problems.append("Give the stage a name.")
    if row.kind == KIND_FORMULA:
        if not row.formula:
            problems.append("Enter a formula.")
        else:
            try:
                formula = validate_formula(row.formula)
            except FormulaError as error:
                problems.append(str(error))
            else:
                if not problems:
                    return StageSpec(name=row.name, formula=formula)
        row.error = " ".join(problems)
        return None
    if not row.terms:
        problems.append(
            "Add at least one stat." if row.kind == KIND_STATS else "Add an input."
        )
    seen: set[str] = set()
    components: list[ScoringComponent] = []
    inputs: list[tuple[int, float]] = []
    for term in row.terms:
        term.weight, term.error = _parse_weight(term.raw_weight)
        if not term.error and term.ref in seen:
            term.error = "Already used in this stage."
        seen.add(term.ref)
        if not term.error:
            if row.kind == KIND_STATS and term.ref not in stats:
                term.error = "Choose a stat."
            elif row.kind == KIND_COMBINE and not (
                term.ref.isdigit() and int(term.ref) < index
            ):
                term.error = "Choose an earlier stage."
        if term.error:
            continue
        if term.weight is None:
            continue
        if row.kind == KIND_STATS:
            stat = stats[term.ref]
            components.append(
                ScoringComponent(stat.key, term.weight, stat.higher_is_better)
            )
        else:
            inputs.append((int(term.ref), float(term.weight)))
    if any(term.error for term in row.terms):
        problems.append("Fix the highlighted terms.")
    row.error = " ".join(problems)
    if row.error:
        return None
    return StageSpec(name=row.name, components=tuple(components), inputs=tuple(inputs))


def build_specs(rows: Sequence[StageRow]) -> tuple[list[StageSpec], list[str]]:
    """Return the engine's stages for ``rows`` and every problem that stops a save.

    The specs are complete only when there are no problems. Problems come from
    each stage first, then from the graph (cycles, unused stages, depth).
    """
    stats = {stat.key: stat for stat in rankable_stats()}
    specs: list[StageSpec] = []
    problems: list[str] = []
    for index, row in enumerate(rows):
        row.error = ""
        spec = _build_spec(row, stats, index)
        if spec is None:
            problems.append(f"Stage {index + 1}: {row.error}")
        else:
            specs.append(spec)
    if not problems:
        problems.extend(validate_graph(specs))
    return specs, problems


def build_stage_preview(
    config: RankingConfig, rows: Sequence[StageRow], *, limit: int = PREVIEW_SIZE
) -> Preview:
    """Score the unsaved graph and return the final top ``limit`` and every stage's top teams.

    ``config`` carries the cohort, season, options and pass mode and need not
    be saved. Nothing is cached.
    """
    specs, problems = build_specs(rows)
    if problems:
        return Preview(problem=problems[0])
    season = resolve_season(config)
    result = score_stage_specs(config, season, specs)
    preview = to_preview(result, season, limit)
    preview.warnings.extend(result.warnings)
    team_ids = {team for stage in result.stages for team, _ in stage.top}
    schools = dict(Team.objects.filter(pk__in=team_ids).values_list("pk", "school"))
    preview.stages = [
        StagePreview(
            name=stage.name,
            kind=stage.kind,
            rows=tuple(
                PreviewRow(
                    rank=place,
                    school=schools.get(team, "Unknown team"),
                    composite=score,
                    imputed=False,
                )
                for place, (team, score) in enumerate(stage.top, start=1)
            ),
        )
        for stage in result.stages
    ]
    return preview


def saved_rows(config: RankingConfig) -> list[StageRow]:
    """Return a saved ranking's stages as editable rows."""
    stages = list(config.stages.prefetch_related("terms__stat"))
    index = {stage.pk: i for i, stage in enumerate(stages)}
    rows: list[StageRow] = []
    for stage in stages:
        kind = KIND_FORMULA if stage.formula else KIND_STATS
        terms = []
        for term in stage.terms.all():
            if term.input_stage_id is not None:
                kind = KIND_COMBINE
            terms.append(
                TermRow(
                    ref=str(index[term.input_stage_id])
                    if term.input_stage_id is not None
                    else (term.stat.key if term.stat else ""),
                    raw_weight=f"{term.weight.normalize():f}",
                    weight=term.weight,
                )
            )
        rows.append(
            StageRow(kind=kind, name=stage.name, formula=stage.formula, terms=terms)
        )
    return rows


@transaction.atomic
def save_stage_ranking(
    config: RankingConfig, owner: User, rows: Sequence[StageRow]
) -> RankingConfig:
    """Save ``config`` and replace its stages with ``rows`` (already validated).

    A new ranking is owned by ``owner``; an existing one keeps its owner. The
    config is saved again after the stages so ``config_hash`` covers them.
    """
    if config._state.adding:
        config.owner = owner
    config.save()
    config.stages.all().delete()
    stats = {stat.key: stat for stat in rankable_stats()}
    created: list[RankingStage] = []
    for position, row in enumerate(rows):
        stage = RankingStage.objects.create(
            config=config,
            position=position,
            name=row.name,
            formula=validate_formula(row.formula).canonical
            if row.kind == KIND_FORMULA
            else "",
        )
        created.append(stage)
        StageTerm.objects.bulk_create(
            StageTerm(
                stage=stage,
                position=place,
                stat=stats[term.ref] if row.kind == KIND_STATS else None,
                input_stage=created[int(term.ref)]
                if row.kind == KIND_COMBINE
                else None,
                weight=term.weight,
            )
            for place, term in enumerate(row.terms)
            if term.weight is not None
        )
    config.save()
    logger.info("Saved multi-step ranking %s with %d stages", config.pk, len(rows))
    return config
