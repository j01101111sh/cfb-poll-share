"""Multi-step rankings: stages that feed one another, scored as a graph.

Pure, like ``rankings.services.scoring``: no ORM and no settings. A ranking is a
list of ``StageSpec`` in order. Each stage is one of:

- **stats**: a weighted recipe over stats (the normal weighted ranking engine);
- **formula**: an algebraic formula over stats (``rankings.services.formula``);
- **combine**: a weighted mix of earlier stages.

A combine stage may read only stages before it, so the graph is a DAG by
construction; ``validate_graph`` rejects anything else (forward references,
unused stages, too deep a chain). The last stage is the ranking.

What passes between stages is chosen by ``stage_pass``:

- ``score`` (default): each input stage's composite is standardized to a z-score
  across the teams it scored, then the combine stage takes the weighted mean.
  Every stage is standardized exactly once, whatever it computed, so a stage
  built on a z-scored recipe, one built on a formula and one built on other
  stages all share one scale and nothing is scaled twice.
- ``rank``: each input stage hands over its ranks and ``combine`` (the consensus
  step) takes the weighted mean rank. Ranks ignore how far apart teams are, so a
  runaway team counts the same as a narrow leader.

A team a combine stage cannot read from every input follows the ranking's
missing-value setting: ``exclude`` drops it, ``average`` scores that input as 0
(the mean z-score) or ranks it just below the stage's list, and ``worst`` scores
that input as the stage's lowest z-score or ranks it just below the list.
"""

import logging
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Final

from rankings.models.ranking_config import (
    CombineMethod,
    MissingPolicy,
    StagePass,
    UnrankedRule,
)
from rankings.services.combine import RankedSource, combine
from rankings.services.formula import Formula
from rankings.services.formula_scoring import score_formula
from rankings.services.scoring import (
    ScoringComponent,
    ScoringOptions,
    ScoringResult,
    StageSummary,
    TeamScore,
    rank_composites,
    score_teams,
    zscores,
)

logger = logging.getLogger(__name__)

MAX_STAGES: Final = 6
# A stats or formula stage is depth 1; a combine stage is one deeper than its deepest input.
MAX_DEPTH: Final = 3
# How many of a stage's best teams are kept for display.
TOP_SIZE: Final = 5

# Stats that already account for who a team played. A stage that reads none of
# them is built on raw numbers, which the builder and page say out loud.
OPPONENT_ADJUSTED_KEYS: Final = frozenset(
    {
        "team.strength_of_schedule",
        "team.strength_of_record",
        "team.sp_rating",
        "team.conference_strength",
        # Opponent-adjusted stats (stats.services.opponent_adjusted); a test keeps
        # this list in step, since this module stays free of the ORM.
        "team.adj_points_for",
        "team.adj_points_against",
        "team.adj_yards_for",
        "team.adj_yards_against",
        "team.adj_passing_yards_for",
        "team.adj_passing_yards_against",
        "team.adj_rushing_yards_for",
        "team.adj_rushing_yards_against",
        "team.adj_yards_per_play_for",
        "team.adj_yards_per_play_against",
        "team.adj_success_rate_for",
        "team.adj_success_rate_against",
        "team.adj_ppa_for",
        "team.adj_ppa_against",
        "team.adj_turnovers_lost",
        "team.adj_turnovers_forced",
        "team.adj_sacks",
        "team.adj_sacks_allowed",
        "team.adj_first_downs_for",
        "team.adj_first_downs_against",
    }
)

KIND_STATS: Final = "stats"
KIND_FORMULA: Final = "formula"
KIND_COMBINE: Final = "combine"


def stage_key(position: int) -> str:
    """Return the key a stage's column and weight use in a result."""
    return f"stage:{position}"


@dataclass(frozen=True, slots=True)
class StageSpec:
    """One stage as the engine reads it.

    ``inputs`` is ``(index of an earlier stage, weight)``. A stage holds exactly
    one of ``formula``, ``components`` or ``inputs``.
    """

    name: str
    formula: Formula | None = None
    components: tuple[ScoringComponent, ...] = ()
    inputs: tuple[tuple[int, float], ...] = ()

    @property
    def kind(self) -> str:
        """Return ``formula``, ``combine`` or ``stats``."""
        if self.formula is not None:
            return KIND_FORMULA
        return KIND_COMBINE if self.inputs else KIND_STATS

    @property
    def stat_keys(self) -> tuple[str, ...]:
        """Return the stats this stage reads itself, in order of use."""
        if self.formula is not None:
            return tuple(self.formula.variables)
        return tuple(c.key for c in self.components)


def all_stat_keys(specs: Sequence[StageSpec]) -> list[str]:
    """Return every stat any stage reads, once each, in order of first use."""
    keys: dict[str, None] = {}
    for spec in specs:
        keys.update(dict.fromkeys(spec.stat_keys))
    return list(keys)


def validate_graph(specs: Sequence[StageSpec]) -> list[str]:
    """Return what is wrong with the stage graph, or an empty list if it is sound.

    The rules: two to ``MAX_STAGES`` stages; unique non-blank names; each stage
    holds exactly one kind of input; a combine stage reads only earlier stages
    (so there is no cycle) with positive weights; every stage but the last feeds
    a later one; the last stage combines; and the chain is at most ``MAX_DEPTH``
    deep.
    """
    problems: list[str] = []
    if len(specs) < 2:
        return ["Add at least two stages: the last one combines the others."]
    if len(specs) > MAX_STAGES:
        problems.append(f"Use at most {MAX_STAGES} stages.")
    names = [spec.name.strip().lower() for spec in specs]
    if any(not name for name in names):
        problems.append("Give every stage a name.")
    if len(set(names)) != len(names):
        problems.append("Stage names must be different from each other.")
    depth: list[int] = []
    used: set[int] = set()
    for index, spec in enumerate(specs):
        label = f"Stage {index + 1} ({spec.name or 'unnamed'})"
        held = sum(
            bool(x) for x in (spec.formula is not None, spec.components, spec.inputs)
        )
        if held != 1:
            problems.append(f"{label} needs exactly one of a formula, stats or inputs.")
        if any(not 0 <= source < index for source, _ in spec.inputs):
            problems.append(f"{label} may only combine stages that come before it.")
        if any(not math.isfinite(weight) or weight <= 0 for _, weight in spec.inputs):
            problems.append(f"{label}: weights must be above 0.")
        sources = [s for s, _ in spec.inputs if 0 <= s < index]
        if len(set(sources)) != len(sources):
            problems.append(f"{label} lists the same stage twice.")
        used.update(sources)
        depth.append(1 + max((depth[s] for s in sources), default=0))
    if max(depth) > MAX_DEPTH:
        problems.append(f"Stages may be chained at most {MAX_DEPTH} deep.")
    if specs[-1].kind != KIND_COMBINE:
        problems.append("The last stage must combine earlier stages.")
    for index, spec in enumerate(specs[:-1]):
        if index not in used:
            problems.append(
                f"Stage {index + 1} ({spec.name or 'unnamed'}) feeds no later stage."
            )
    return problems


def neutrality_warnings(specs: Sequence[StageSpec]) -> list[str]:
    """Name each stats or formula stage that reads nothing adjusted for opponents.

    Season stats are raw numbers: an offense that played weak defenses looks the
    same as one that played strong ones. A stage that reads strength of
    schedule, SP+ or another opponent-aware stat is left out of the list.
    """
    return [
        f"{spec.name} reads raw stats that are not adjusted for opponent strength."
        for spec in specs
        if spec.kind != KIND_COMBINE
        and not OPPONENT_ADJUSTED_KEYS.intersection(spec.stat_keys)
    ]


@dataclass(slots=True)
class _Stage:
    """A stage's output while the graph is scored."""

    composites: dict[int, float]
    warnings: list[str] = field(default_factory=list)
    # Combine stages only: what each team earned from each input, and where an input was filled in.
    contributions: dict[int, dict[str, float]] = field(default_factory=dict)
    imputed: dict[int, tuple[str, ...]] = field(default_factory=dict)
    excluded: set[int] = field(default_factory=set)
    weights: dict[str, float] = field(default_factory=dict)


def _leaf(
    matrix: Mapping[int, Mapping[str, float | None]],
    spec: StageSpec,
    options: ScoringOptions,
) -> _Stage:
    """Score a stats or formula stage with the engine its kind uses."""
    if spec.formula is not None:
        result = score_formula(matrix, spec.formula, options.missing_policy)
    else:
        result = score_teams(matrix, spec.components, options)
    return _Stage(
        composites={s.team_id: s.composite for s in result.scores},
        warnings=[f"{spec.name}: {w}" for w in result.warnings],
    )


def _input_zscores(
    spec: StageSpec, stages: Sequence[_Stage]
) -> dict[int, dict[int, float]]:
    """Return each input stage's z-score per team.

    A stage with no spread has no z-scores: every team it scored counts as 0.
    """
    values: dict[int, dict[int, float]] = {}
    for source, _weight in spec.inputs:
        composites = stages[source].composites
        standard = zscores(composites)
        values[source] = (
            dict.fromkeys(composites, 0.0) if standard is None else standard
        )
    return values


def _combine_scores(
    spec: StageSpec, stages: Sequence[_Stage], policy: MissingPolicy
) -> _Stage:
    """Combine earlier stages by the weighted mean of their z-scores."""
    values = _input_zscores(spec, stages)
    total = math.fsum(weight for _, weight in spec.inputs)
    shares = {source: weight / total for source, weight in spec.inputs}
    teams = {team for per in values.values() for team in per}
    stage = _Stage(composites={}, weights={stage_key(s): v for s, v in shares.items()})
    fill = {
        source: min(per.values(), default=0.0) if policy == MissingPolicy.WORST else 0.0
        for source, per in values.items()
    }
    for team in sorted(teams):
        missing = [s for s in shares if team not in values[s]]
        if missing and policy == MissingPolicy.EXCLUDE:
            stage.excluded.add(team)
            continue
        parts = {stage_key(s): shares[s] * values[s].get(team, fill[s]) for s in shares}
        stage.contributions[team] = parts
        stage.composites[team] = math.fsum(parts.values())
        if missing:
            stage.imputed[team] = tuple(stage_key(s) for s in missing)
    return stage


def _combine_ranks(
    spec: StageSpec, stages: Sequence[_Stage], policy: MissingPolicy
) -> _Stage:
    """Combine earlier stages by weighted mean rank, using the consensus step.

    A team an input did not score is ranked just below that input's list, unless
    the policy is ``exclude`` (it is dropped). The composite is how many places
    the team sits above the bottom of the longest list, so higher is better.
    """
    total = math.fsum(weight for _, weight in spec.inputs)
    shares = {source: weight / total for source, weight in spec.inputs}
    ranked = {s: rank_composites(stages[s].composites) for s in shares}
    sources = [
        RankedSource.of(stage_key(s), weight, ranked[s]) for s, weight in spec.inputs
    ]
    rule = (
        UnrankedRule.LISTED_ONLY
        if policy == MissingPolicy.EXCLUDE
        else UnrankedRule.PLACEHOLDER
    )
    merged = combine(sources, CombineMethod.AVERAGE_RANK, rule)
    longest = max(len(r) for r in ranked.values())
    stage = _Stage(composites={}, weights={stage_key(s): v for s, v in shares.items()})
    for item in merged:
        missing = [s for s in shares if item.key not in ranked[s]]
        if missing and policy == MissingPolicy.EXCLUDE:
            stage.excluded.add(item.key)
            continue
        stage.composites[item.key] = longest + 1 - item.score
        stage.contributions[item.key] = {
            stage_key(s): shares[s]
            * (longest + 1 - ranked[s].get(item.key, len(ranked[s]) + 1))
            for s in shares
        }
        if missing:
            stage.imputed[item.key] = tuple(stage_key(s) for s in missing)
    return stage


def _summary(spec: StageSpec, stage: _Stage) -> StageSummary:
    """Return a stage's name, kind, size and best teams."""
    ranks = rank_composites(stage.composites)
    best = sorted(stage.composites, key=lambda team: (ranks[team], team))[:TOP_SIZE]
    return StageSummary(
        name=spec.name,
        kind=spec.kind,
        count=len(stage.composites),
        top=tuple((team, stage.composites[team]) for team in best),
    )


def score_stages(
    matrix: Mapping[int, Mapping[str, float | None]],
    specs: Sequence[StageSpec],
    options: ScoringOptions | None = None,
    stage_pass: str = StagePass.SCORE,
) -> ScoringResult:
    """Score the whole graph and return the last stage as the ranking.

    ``matrix`` maps team id to ``{stat key: value}`` and must hold every stat any
    stage reads. The result's weights and contributions are the last stage's
    inputs (keyed ``stage:<index>``); ``stages`` carries every stage's best teams.

    Raises:
        ValueError: If the graph is not valid (see ``validate_graph``).
    """
    problems = validate_graph(specs)
    if problems:
        raise ValueError(" ".join(problems))
    options = options or ScoringOptions()
    policy = MissingPolicy(options.missing_policy)
    stages: list[_Stage] = []
    for spec in specs:
        if spec.kind == KIND_COMBINE:
            combiner = (
                _combine_ranks if stage_pass == StagePass.RANK else _combine_scores
            )
            stages.append(combiner(spec, stages, policy))
        else:
            stages.append(_leaf(matrix, spec, options))
    last = stages[-1]
    ranks = rank_composites(last.composites)
    scores = tuple(
        sorted(
            (
                TeamScore(
                    team_id=team,
                    composite=composite,
                    rank=ranks[team],
                    contributions=last.contributions[team],
                    imputed=last.imputed.get(team, ()),
                )
                for team, composite in last.composites.items()
            ),
            key=lambda score: (score.rank, score.team_id),
        )
    )
    scored = set(last.composites)
    seen = {team for stage in stages for team in stage.composites}
    warnings = [w for stage in stages for w in stage.warnings]
    warnings.extend(neutrality_warnings(specs))
    if not scores:
        warnings.append("No team was scored by every stage.")
    logger.debug("Scored %d stages, %d teams ranked", len(specs), len(scores))
    return ScoringResult(
        scores=scores,
        weights=last.weights,
        excluded=tuple(sorted(seen - scored)),
        warnings=tuple(warnings),
        stages=tuple(
            _summary(spec, stage) for spec, stage in zip(specs, stages, strict=True)
        ),
    )
