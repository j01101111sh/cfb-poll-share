"""An unsaved ranking recipe, rebuilt from what the builder posted.

The builder can score a recipe before it is saved (the preview). A backtest of
that recipe runs later, in a worker, so the recipe travels as plain text
(``DraftRecipe``) and is rebuilt here with the same form and row parser the
builder uses. Nothing is written: the config stays unsaved and carries its stat
rows in ``RankingConfig.draft_components``, which ``config_components`` and the
config hash read in place of saved components.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass

from rankings.forms.ranking_builder import RankingBuilderForm
from rankings.models import RankingConfig
from rankings.services.builder import parse_rows, row_errors
from rankings.services.config_hash import compute_config_hash
from rankings.services.scoring import ScoringComponent

logger = logging.getLogger(__name__)


class DraftError(ValueError):
    """The posted recipe is not valid; the message is for the member."""


@dataclass(frozen=True, slots=True)
class DraftRecipe:
    """The posted builder fields: option values, then parallel stat and weight lists."""

    options: tuple[tuple[str, str], ...]
    stats: tuple[str, ...]
    weights: tuple[str, ...]


def recipe_from_post(
    data: Mapping[str, str], stats: list[str], weights: list[str]
) -> DraftRecipe:
    """Capture the builder's option fields and stat rows from a POST."""
    names = RankingBuilderForm.Meta.fields
    options = tuple((name, data[name]) for name in names if name in data)
    return DraftRecipe(options, tuple(stats), tuple(weights))


def build_draft(recipe: DraftRecipe) -> RankingConfig:
    """Return an unsaved config scoring ``recipe``'s rows. Raises ``DraftError``."""
    data = dict(recipe.options)
    # The title does not affect scoring, so a blank one must not block a draft.
    data["title"] = data.get("title") or "Draft"
    form = RankingBuilderForm(data, instance=RankingConfig())
    if not form.is_valid():
        raise DraftError(str(next(iter(form.errors.values()))[0]))
    rows = parse_rows(list(recipe.stats), list(recipe.weights))
    if problems := row_errors(rows):
        raise DraftError(problems[0])
    config = form.instance
    config.draft_components = tuple(
        ScoringComponent(row.stat.key, row.weight, row.stat.higher_is_better)
        for row in rows
        if row.weight is not None
    )
    config.config_hash = compute_config_hash(config)
    return config
