"""The fingerprint of everything that can change a ranking's result."""

import hashlib
import json
import logging
from collections import defaultdict
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal

from rankings.models.ranking_config import RankingConfig
from rankings.services.formula import FormulaError, parse_formula
from rankings.services.game_filter import GameFilter
from rankings.services.prior_blend import canonical_prior
from rankings.services.rule_conditions import RuleConditions
from stats.services.opponent_adjusted_options import DEFAULT_OPTIONS

logger = logging.getLogger(__name__)

# Bump when scoring changes in a way the options cannot show, so old hashes
# stop matching results computed by the new code.
HASH_VERSION = 1

_rows_being_replaced: ContextVar[bool] = ContextVar(
    "rows_being_replaced", default=False
)


@contextmanager
def replacing_rows() -> Generator[None]:
    """Skip the per-row hash refresh while a config's rows are replaced.

    Deleting rows sends a signal for each, and each one would recompute the hash.
    The caller must save the config afterwards, which computes it once.
    """
    token = _rows_being_replaced.set(True)
    try:
        yield
    finally:
        _rows_being_replaced.reset(token)


def rows_being_replaced() -> bool:
    """Return whether the caller will refresh the hash itself."""
    return _rows_being_replaced.get()


def _weight_text(weight: Decimal) -> str:
    """Return a weight in one canonical form, so 1, 1.0 and 1.0000 agree."""
    return format(Decimal(weight).normalize(), "f")


def points_rules_payload(config: RankingConfig) -> list[list[object]]:
    """Return a game-points ranking's rules as sorted, JSON-ready lists.

    A rule with no conditions and no tier is written as it was before those
    existed, so older rankings keep their hash. A tiered rule also carries its
    place in the tier, because the first matching rule wins.
    """
    payload: list[list[object]] = []
    seen: defaultdict[int, int] = defaultdict(int)
    for rule in config.points_rules.select_related("stat", "opponent_conference"):
        entry: list[object] = [
            rule.kind,
            rule.stat.key if rule.stat else "",
            rule.comparison,
            rule.threshold,
            rule.margin_min,
            rule.margin_max,
            _weight_text(rule.points),
        ]
        conditions = RuleConditions.from_rule(rule).as_dict()
        if conditions:
            entry.append(conditions)
        if rule.tier is not None:
            entry.append(["tier", rule.tier, seen[rule.tier]])
            seen[rule.tier] += 1
        payload.append(entry)
    return sorted(payload, key=str)


def canonical_adjust(config: RankingConfig) -> dict[str, object] | None:
    """Return the non-default adjustment options in one form, or None."""
    options = config.adjust_options
    if options == DEFAULT_OPTIONS:
        return None
    return {
        "penalty": _weight_text(Decimal(str(options.ridge))),
        "home_field": options.home_field,
    }


def stages_payload(config: RankingConfig) -> list[list[object]]:
    """Return a multi-step ranking's stages as JSON-ready lists, in stage order.

    Each stage is ``[name, canonical formula, terms]``; a term is a stat key or
    the index of the earlier stage it reads, with its weight. Terms are sorted
    so their order does not matter.
    """
    stages = list(config.stages.prefetch_related("terms__stat"))
    index = {stage.pk: i for i, stage in enumerate(stages)}
    return [
        [
            stage.name,
            canonical_formula(stage.formula) if stage.formula else "",
            sorted(
                (
                    [
                        term.stat.key if term.stat else "",
                        index.get(term.input_stage_id, -1)
                        if term.input_stage_id is not None
                        else -1,
                        _weight_text(term.weight),
                    ]
                    for term in stage.terms.all()
                ),
                key=str,
            ),
        ]
        for stage in stages
    ]


def canonical_formula(text: str) -> str:
    """Return ``text`` in canonical form, or the trimmed text if it does not parse.

    A formula that fails to parse cannot be saved through the builder; the
    fallback only keeps the hash defined for a row edited by hand.
    """
    try:
        return parse_formula(text).canonical
    except FormulaError:
        return text.strip()


def compute_config_hash(config: RankingConfig) -> str:
    """Return a SHA-256 hex digest of ``config``'s options and components.

    Included: season (``current`` when blank), cohort and conference,
    normalization, missing-value policy, and each component's stat key,
    weight and polarity; for a formula ranking its canonical formula; for a hand-ordered ranking also its week and the
    teams in order; for a consensus ranking also its method, unranked rule and
    weighted sources. Excluded: title, slug, owner, visibility, fork link
    and timestamps, which cannot change the result. Components are sorted by
    stat key, so their order does not matter.
    """
    components: list[list[str | bool]] = []
    if config.draft_components is not None:
        # An unsaved draft: hash its rows so two drafts never share a cache key.
        components = sorted(
            [row.key, _weight_text(Decimal(row.weight)), row.higher_is_better]
            for row in config.draft_components
        )
    elif not config._state.adding:
        rows = config.components.select_related("stat")
        components = sorted(
            [row.stat.key, _weight_text(row.weight), row.stat.higher_is_better]
            for row in rows
        )
    payload: dict[str, object] = {
        "v": HASH_VERSION,
        "season": config.season_id if config.season_id is not None else "current",
        "cohort": config.cohort,
        "conference": config.conference_id,
        "normalization": config.normalization,
        "missing_policy": config.missing_policy,
        "components": components,
    }
    if (prior := canonical_prior(config)) is not None:
        # Only rankings that blend in the previous season carry this key, so
        # every other ranking keeps its hash.
        payload["prior"] = prior
    if config.recency_half_life_weeks is not None:
        # Only rankings that weight recent games carry this key, so every other
        # ranking keeps its hash.
        payload["recency"] = int(config.recency_half_life_weeks)
    if (adjust := canonical_adjust(config)) is not None:
        # Only rankings that change the adjustment carry this key (ADR 0017).
        payload["adjust"] = adjust
    if (games := GameFilter.from_config(config).canonical()) is not None:
        # Only rankings with a game filter carry this key, so every other
        # ranking keeps its hash (docs/game-filters.md).
        payload["games"] = games
    if config.is_algebraic:
        # Only formula rankings carry this key, so every weighted ranking keeps
        # its hash. The canonical form ignores spacing and short stat names.
        payload["formula"] = canonical_formula(config.formula)
    if config.is_manual:
        # Only hand-ordered rankings carry these keys, so every formula ranking
        # keeps the hash it had before manual mode existed. Notes are left out:
        # they cannot change the order.
        payload["mode"] = config.mode
        payload["week"] = config.week_key
        payload["order"] = (
            []
            if config._state.adding
            else list(config.manual_entries.values_list("team_id", flat=True))
        )
    if config.is_points:
        # Same idea: only game-points rankings carry these keys. Rule order does
        # not change a result, so rules are sorted.
        payload["mode"] = config.mode
        payload["aggregation"] = config.aggregation
        payload["rules"] = [] if config._state.adding else points_rules_payload(config)
    if config.is_consensus:
        # Only consensus rankings carry these keys, so no other hash changes.
        payload["combine"] = [config.combine_method, config.unranked_rule]
        payload["sources"] = (
            []
            if config._state.adding
            else sorted(
                [
                    s.kind,
                    s.poll_type,
                    s.rating_system,
                    s.source_id or 0,
                    _weight_text(s.weight),
                ]
                for s in config.consensus_sources.all()
            )
        )
    if config.is_staged:
        # Only multi-step rankings carry these keys. Stage order matters (inputs
        # point at positions), and names are kept because a cached result
        # carries them.
        payload["mode"] = config.mode
        payload["stage_pass"] = config.stage_pass
        payload["stages"] = [] if config._state.adding else stages_payload(config)
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def refresh_config_hash(config: RankingConfig) -> None:
    """Recompute and store ``config.config_hash`` if it changed.

    Uses ``update()`` so ``updated_at`` and the save hook are left alone.
    """
    new_hash = compute_config_hash(config)
    if new_hash != config.config_hash:
        RankingConfig.objects.filter(pk=config.pk).update(config_hash=new_hash)
        config.config_hash = new_hash
        logger.debug("Ranking config %s hash refreshed", config.pk)
