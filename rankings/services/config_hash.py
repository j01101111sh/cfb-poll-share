"""The fingerprint of everything that can change a ranking's result."""

import hashlib
import json
import logging
from decimal import Decimal

from rankings.models.ranking_config import RankingConfig

logger = logging.getLogger(__name__)

# Bump when scoring changes in a way the options cannot show, so old hashes
# stop matching results computed by the new code.
HASH_VERSION = 1


def _weight_text(weight: Decimal) -> str:
    """Return a weight in one canonical form, so 1, 1.0 and 1.0000 agree."""
    return format(Decimal(weight).normalize(), "f")


def compute_config_hash(config: RankingConfig) -> str:
    """Return a SHA-256 hex digest of ``config``'s options and components.

    Included: season (``current`` when blank), cohort and conference,
    normalization, missing-value policy, and each component's stat key,
    weight and polarity. Excluded: title, slug, owner, visibility, fork link
    and timestamps, which cannot change the result. Components are sorted by
    stat key, so their order does not matter.
    """
    components: list[list[str | bool]] = []
    if not config._state.adding:
        rows = config.components.select_related("stat")
        components = sorted(
            [row.stat.key, _weight_text(row.weight), row.stat.higher_is_better]
            for row in rows
        )
    payload = {
        "v": HASH_VERSION,
        "season": config.season_id if config.season_id is not None else "current",
        "cohort": config.cohort,
        "conference": config.conference_id,
        "normalization": config.normalization,
        "missing_policy": config.missing_policy,
        "components": components,
    }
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
