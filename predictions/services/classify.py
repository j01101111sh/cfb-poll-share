"""Make a predictive model from a ranking ("Make predictive")."""

import hashlib
import json
import logging
import secrets
from typing import Any

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils.text import slugify

from accounts.models import User
from predictions.models import AuditEventKind, PredictiveModel
from predictions.services.audit import record_event
from predictions.services.margin import DEFAULT_HFA
from rankings.models import Normalization, RankingConfig
from rankings.services.access import require_edit
from rankings.services.config_hash import canonical_adjust
from rankings.services.formula import parse_formula
from rankings.services.game_filter import GameFilter
from rankings.services.game_points import config_rules
from rankings.services.prior_blend import canonical_prior
from rankings.services.stage_config import stages_snapshot

logger = logging.getLogger(__name__)

# Bump when the snapshot's shape changes, so old hashes stay distinguishable.
SNAPSHOT_VERSION = 1

# Longest base slug; ``PredictiveModel.base_slug`` allows 40.
BASE_SLUG_LENGTH = 40

# Tries at finding a free slug before giving up (each retry adds new randomness).
SLUG_ATTEMPTS = 5


def _rules_snapshot(config: RankingConfig) -> list[dict[str, Any]]:
    """Copy a game-points ranking's rules by value.

    Rules with no tier are sorted by content, since their order changes nothing.
    Tiered rules follow, in tier order then rule order, which scoring relies on.
    Only rules with conditions or a tier carry those keys, so older recipes keep
    their hash.
    """
    additive: list[dict[str, Any]] = []
    tiered: list[tuple[int, dict[str, Any]]] = []
    for spec in config_rules(config):
        entry: dict[str, Any] = {
            "kind": spec.kind,
            "stat": spec.stat_key,
            "comparison": spec.comparison,
            "threshold": spec.threshold,
            "margin_min": spec.margin_min,
            "margin_max": spec.margin_max,
            "points": spec.points,
            "description": spec.description,
        }
        if conditions := spec.conditions.as_dict():
            entry["conditions"] = conditions
        if spec.tier is None:
            additive.append(entry)
        else:
            entry["tier"] = spec.tier
            tiered.append((spec.tier, entry))
    additive.sort(key=lambda rule: json.dumps(rule, sort_keys=True))
    # A stable sort keeps the rule order inside each tier.
    tiered.sort(key=lambda pair: pair[0])
    return additive + [entry for _, entry in tiered]


def snapshot_config(config: RankingConfig) -> dict[str, Any]:
    """Return ``config``'s recipe as plain JSON-serializable data.

    Everything that can change the ranking's result is copied by value: the
    options and each component's stat key, weight and polarity. A blank season
    stays ``None`` (the current season), as in ``config_hash``. Components are
    sorted by stat key so the snapshot does not depend on row order.

    A formula ranking has no components. Its snapshot carries ``formula``, the
    canonical text (full stat keys, one spelling), so spacing and short stat
    names cannot make two copies of one recipe look different, and a model's
    formula can never change after it is locked. Its normalization is always
    ``zscore``: picks standardize the formula's value across the cohort at each
    cutoff, then use the z-score margin parameters (ADR 0006,
    docs/formula-rankings.md). Weighted rankings carry no ``formula`` key, so
    their snapshots and hashes are unchanged.
    """
    components = sorted(
        (
            {
                "stat": row.stat.key,
                "weight": format(row.weight.normalize(), "f"),
                "higher_is_better": row.stat.higher_is_better,
            }
            for row in config.components.select_related("stat")
        ),
        key=lambda item: str(item["stat"]),
    )
    snapshot: dict[str, Any] = {
        "v": SNAPSHOT_VERSION,
        "season": config.season_id,
        "cohort": config.cohort,
        "conference": config.conference_id,
        "normalization": config.normalization,
        "missing_policy": config.missing_policy,
        "components": components,
    }
    if (prior := canonical_prior(config)) is not None:
        # Only recipes that blend in the previous season carry this key, so every
        # other model keeps its snapshot and hash. The setting is frozen with the
        # model and read back at every cutoff (docs/prior-season-blend.md).
        snapshot["prior"] = prior
    if config.recency_half_life_weeks is not None:
        # Frozen with the model like the prior-season setting, so it cannot
        # change after locking (docs/recency-weighting.md).
        snapshot["recency_half_life_weeks"] = int(config.recency_half_life_weeks)
    if (adjust := canonical_adjust(config)) is not None:
        # Frozen with the model, so a later edit never changes its scores.
        snapshot["adjust"] = adjust
    if (games := GameFilter.from_config(config).canonical()) is not None:
        # Only recipes with a game filter carry this key. It is frozen with the
        # model and read back at every cutoff (docs/game-filters.md).
        snapshot["game_filter"] = games
    if config.is_points:
        # Only game-points recipes carry these keys, so every other model keeps
        # the snapshot (and hash) it had before this mode existed. The rules are
        # copied by value, with their wording, so the model never changes.
        snapshot["mode"] = config.mode
        snapshot["aggregation"] = config.aggregation
        snapshot["rules"] = _rules_snapshot(config)
        # The margin model expects z-score composites; scores are standardized.
        snapshot["normalization"] = Normalization.ZSCORE
    if config.is_staged:
        # Only multi-step recipes carry these keys. The whole stage graph is
        # copied by value. The final scores are standardized for the margin
        # model, so ``normalization`` says z-score and the recipe's own choice
        # for stats stages is kept apart.
        snapshot["mode"] = config.mode
        snapshot["stage_pass"] = config.stage_pass
        snapshot["stage_normalization"] = config.normalization
        snapshot["stages"] = stages_snapshot(config)
        snapshot["normalization"] = Normalization.ZSCORE.value
    if config.is_algebraic:
        snapshot["formula"] = parse_formula(config.formula).canonical
        snapshot["normalization"] = Normalization.ZSCORE.value
    return snapshot


def hash_snapshot(snapshot: dict[str, Any]) -> str:
    """Return a SHA-256 hex digest of ``snapshot`` in canonical JSON form."""
    encoded = json.dumps(snapshot, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def _base_slug(name: str) -> str:
    """Return a slug stem for ``name``, never empty."""
    return slugify(name)[:BASE_SLUG_LENGTH].strip("-") or "model"


def _free_base_slug(name: str) -> str:
    """Return a base slug whose version 1 is not taken yet.

    The slug is unique across the instance, so a name another member already
    used gets a short random suffix (``secrets``, since slugs are public).
    """
    base = _base_slug(name)
    candidate = base
    for _ in range(SLUG_ATTEMPTS):
        if not PredictiveModel.objects.filter(base_slug=candidate).exists():
            return candidate
        suffix = f"-{secrets.token_hex(2)}"
        candidate = base[: BASE_SLUG_LENGTH - len(suffix)] + suffix
    raise RuntimeError("Could not find a free model slug")  # pragma: no cover


def make_predictive(
    user: User,
    ranking: RankingConfig,
    *,
    name: str | None = None,
    hfa_points: float = DEFAULT_HFA,
) -> PredictiveModel:
    """Create version 1 of a predictive model from ``ranking``'s current recipe.

    The recipe is copied, so editing or deleting the ranking afterwards never
    changes the model. The new model belongs to ``user`` and is ``link_only``
    until they publish it. It tracks games that kick off after this moment;
    nothing is back-filled.

    Only the ranking's owner may classify it, the same rule as editing it. Others
    fork the ranking first and classify their own copy.

    Raises:
        PermissionDenied: If ``user`` does not own ``ranking``.
        ValidationError: If the ranking is hand-ordered, has no stats or ``hfa_points`` is out
            of range.
    """
    require_edit(user, ranking)
    if ranking.is_manual:
        raise ValidationError(
            {
                "__all__": "A hand-ordered ranking cannot be made predictive: it has "
                "no formula to grade, and a hand-made order cannot be proven to "
                "ignore results that came after it was written."
            }
        )
    snapshot = snapshot_config(ranking)
    if (
        not snapshot["components"]
        and not snapshot.get("rules")
        and not snapshot.get("stages")
        and "formula" not in snapshot
    ):
        raise ValidationError(
            {"__all__": "Add at least one stat, rule or formula before classifying."}
        )
    model_name = (name or ranking.title).strip()[:120] or "Model"
    with transaction.atomic():
        for _ in range(SLUG_ATTEMPTS):
            base = _free_base_slug(model_name)
            model = PredictiveModel(
                owner=user,
                name=model_name,
                base_slug=base,
                version=1,
                slug=f"{base}-v1",
                source_ranking=ranking,
                config_snapshot=snapshot,
                config_hash=hash_snapshot(snapshot),
                hfa_points=hfa_points,
            )
            model.clean()
            try:
                with transaction.atomic():
                    model.save()
            except IntegrityError:
                # Two members picked the same name at the same moment.
                continue
            record_event(
                model,
                AuditEventKind.CLASSIFIED,
                actor=user,
                detail={"ranking_id": ranking.pk, "config_hash": model.config_hash},
            )
            logger.info(
                "Predictive model %s made from ranking %s by user %s",
                model.pk,
                ranking.pk,
                user.pk,
            )
            return model
    raise RuntimeError("Could not save the model")  # pragma: no cover
