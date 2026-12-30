"""What the formula builder needs: validating a formula, previewing it, saving it.

Parsing and evaluating live in ``rankings.services.formula``; scoring in
``rankings.services.formula_scoring``. This module adds the checks that need the
database (does each stat exist and may a ranking use it) and the member-facing
pieces. Nothing here calls CFBD.
"""

import difflib
import logging
from typing import TYPE_CHECKING

from django.db import transaction

from rankings.models import RankingConfig
from rankings.services.as_of import split_availability
from rankings.services.builder import (
    PREVIEW_SIZE,
    Preview,
    rankable_stats,
    to_preview,
)
from rankings.services.compute import resolve_season, score_formula_config
from rankings.services.config_hash import replacing_rows
from rankings.services.formula import Formula, FormulaError, parse_formula

if TYPE_CHECKING:
    from accounts.models import User

logger = logging.getLogger(__name__)

# Close matches offered when a stat name is not recognized.
SUGGESTION_COUNT = 3


def validate_formula(text: str) -> Formula:
    """Parse ``text`` and check that every stat in it can be ranked on.

    Raises ``FormulaError`` naming the problem. An unknown stat suggests the
    closest names.
    """
    formula = parse_formula(text.strip())
    known = [stat.key for stat in rankable_stats()]
    for key in formula.variables:
        if key not in known:
            close = difflib.get_close_matches(key, known, n=SUGGESTION_COUNT)
            hint = f" Did you mean {', '.join(close)}?" if close else ""
            raise FormulaError(f"Unknown stat {key!r}.{hint}")
    return formula


def build_formula_preview(
    config: RankingConfig, text: str, *, limit: int = PREVIEW_SIZE
) -> Preview:
    """Score the unsaved formula and return its top ``limit`` teams.

    ``config`` carries the options and cohort and need not be saved. A formula
    that does not parse, or names an unknown stat, gives a ``problem`` for the
    panel instead of a result. Nothing is cached.
    """
    if not text.strip():
        return Preview(problem="Enter a formula to see the top 25.")
    try:
        validate_formula(text)
    except FormulaError as error:
        return Preview(problem=str(error))
    config.formula = text.strip()
    season = resolve_season(config)
    if config.needs_game_level:
        formula = parse_formula(config.formula)
        _usable, unavailable = split_availability(
            list(formula.variables), filtered=config.has_game_filter
        )
        if unavailable:
            return Preview(
                problem="A formula needs every stat it reads, and these have no "
                "game-by-game source for the game filters or recency: "
                + ", ".join(unavailable)
            )
    result = score_formula_config(config, season)
    preview = to_preview(result, season, limit)
    preview.warnings.extend(result.warnings)
    return preview


@transaction.atomic
def save_formula_ranking(config: RankingConfig, owner: User) -> RankingConfig:
    """Save ``config`` (its ``formula`` already validated) and clear stale components.

    A new ranking is owned by ``owner``; an existing one keeps its owner. A
    formula ranking has no components, so any left from before are removed and
    the config is saved again so ``config_hash`` is current.
    """
    if config._state.adding:
        config.owner = owner
    config.formula = config.formula.strip()
    config.save()
    with replacing_rows():
        config.components.all().delete()
    config.save()
    logger.info("Saved formula ranking %s", config.pk)
    return config
