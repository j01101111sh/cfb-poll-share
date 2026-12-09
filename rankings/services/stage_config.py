"""Load a saved multi-step ranking into the engine's stage specs."""

import logging
from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Any

from rankings.models import RankingConfig
from rankings.services.formula import parse_formula
from rankings.services.scoring import ScoringComponent
from rankings.services.stages import StageSpec

logger = logging.getLogger(__name__)


def config_specs(config: RankingConfig) -> list[StageSpec]:
    """Return ``config``'s stages, in order, as the engine reads them.

    A stage's inputs are indices into the returned list, so the list is the
    graph. Raises ``FormulaError`` if a stage's formula does not parse.
    """
    stages = list(config.stages.prefetch_related("terms__stat", "terms__input_stage"))
    index = {stage.pk: i for i, stage in enumerate(stages)}
    specs: list[StageSpec] = []
    for stage in stages:
        terms = list(stage.terms.all())
        specs.append(
            StageSpec(
                name=stage.name,
                formula=parse_formula(stage.formula) if stage.formula else None,
                components=tuple(
                    ScoringComponent(
                        key=t.stat.key,
                        weight=t.weight,
                        higher_is_better=t.stat.higher_is_better,
                    )
                    for t in terms
                    if t.stat is not None
                ),
                inputs=tuple(
                    (index[t.input_stage_id], float(t.weight))
                    for t in terms
                    if t.input_stage_id is not None and t.input_stage_id in index
                ),
            )
        )
    return specs


def stage_labels(specs: Sequence[StageSpec]) -> dict[str, str]:
    """Return ``{stage:<index>: name}`` for every stage."""
    return {f"stage:{i}": spec.name for i, spec in enumerate(specs)}


def stages_snapshot(config: RankingConfig) -> list[dict[str, object]]:
    """Return the stage graph by value, for a predictive model's frozen recipe.

    Each stage keeps its name, canonical formula and terms (a stat key with its
    polarity, or the index of the earlier stage it reads, and the weight), so a
    locked model never changes if the ranking is edited afterwards.
    """
    stages = list(config.stages.prefetch_related("terms__stat"))
    index = {stage.pk: i for i, stage in enumerate(stages)}
    return [
        {
            "name": stage.name,
            "formula": parse_formula(stage.formula).canonical if stage.formula else "",
            "terms": [
                {
                    "stat": term.stat.key if term.stat else "",
                    "higher_is_better": term.stat.higher_is_better
                    if term.stat
                    else True,
                    "input": index[term.input_stage_id]
                    if term.input_stage_id is not None
                    else -1,
                    "weight": format(term.weight.normalize(), "f"),
                }
                for term in stage.terms.all()
            ],
        }
        for stage in stages
    ]


def snapshot_specs(stages: Sequence[Mapping[str, Any]]) -> list[StageSpec]:
    """Return the engine's stages for a frozen ``stages_snapshot``."""
    return [
        StageSpec(
            name=stage["name"],
            formula=parse_formula(stage["formula"]) if stage["formula"] else None,
            components=tuple(
                ScoringComponent(
                    key=term["stat"],
                    weight=Decimal(term["weight"]),
                    higher_is_better=term["higher_is_better"],
                )
                for term in stage["terms"]
                if term["stat"]
            ),
            inputs=tuple(
                (term["input"], float(term["weight"]))
                for term in stage["terms"]
                if term["input"] >= 0
            ),
        )
        for stage in stages
    ]
