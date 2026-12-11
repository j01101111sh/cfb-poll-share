"""Starter ranking templates and "start from template".

Templates live in ``rankings/data/ranking_templates.json``, which is versioned
in git and validated when it loads. They are not database rows, so there is
nothing to seed and nothing to drift: a user's copy is an ordinary
``RankingConfig`` that never refers back to the file, which is why a later edit
to a template cannot change a copy that already exists.
"""

import json
import logging
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, cast

from django.db import transaction

from rankings.models import RankingComponent, RankingConfig
from stats.models import StatDefinition, StatEntity
from stats.services.stat_definition_specs import load_specs

if TYPE_CHECKING:
    from accounts.models import User

logger = logging.getLogger(__name__)

# The file's format version. Bump it when the shape of an entry changes.
FILE_FORMAT_VERSION = 1

DEFAULT_PATH = (
    Path(__file__).resolve().parent.parent / "data" / "ranking_templates.json"
)


class RankingTemplateFileError(ValueError):
    """The templates file is missing, malformed or inconsistent."""


class UnknownTemplateError(LookupError):
    """No template has the requested key."""


class MissingStatDefinitionsError(RuntimeError):
    """A template's stats are not in the database, so the seed has not run."""


@dataclass(frozen=True, slots=True)
class TemplateComponent:
    """One weighted stat of a template."""

    stat_key: str
    weight: Decimal


@dataclass(frozen=True, slots=True)
class RankingTemplate:
    """A starter recipe: a title, a description and weighted team stats."""

    key: str
    title: str
    description: str
    components: tuple[TemplateComponent, ...]


def _parse_weight(where: str, raw: object) -> Decimal:
    """Return a positive weight from its JSON string, or raise."""
    if not isinstance(raw, str):
        raise RankingTemplateFileError(f"{where}: weight must be a string")
    try:
        weight = Decimal(raw)
    except InvalidOperation as error:
        raise RankingTemplateFileError(f"{where}: bad weight {raw!r}") from error
    # Matches the component model: up to 4 decimal places, always positive.
    if (
        not weight.is_finite()
        or weight <= 0
        or weight != weight.quantize(Decimal("0.0001"))
    ):
        raise RankingTemplateFileError(
            f"{where}: weight must be positive with at most 4 decimals"
        )
    return weight


def _parse_template(
    index: int, entry: object, rankable_stats: frozenset[str]
) -> RankingTemplate:
    """Check one raw template and return it."""
    where = f"template {index}"
    if not isinstance(entry, dict):
        raise RankingTemplateFileError(f"{where} is not an object")
    expected = {"key", "title", "description", "components"}
    if entry.keys() != expected:
        raise RankingTemplateFileError(
            f"{where}: fields must be exactly {sorted(expected)}"
        )
    key, title, description = entry["key"], entry["title"], entry["description"]
    if not all(isinstance(v, str) and v for v in (key, title, description)):
        raise RankingTemplateFileError(f"{where}: text fields must be non-empty")
    where = f"template {key}"
    title_limit = cast(int, RankingConfig._meta.get_field("title").max_length)
    if len(title) > title_limit:
        raise RankingTemplateFileError(f"{where}: title is too long")
    raw_components = entry["components"]
    if not isinstance(raw_components, list) or not raw_components:
        raise RankingTemplateFileError(f"{where}: needs at least one component")
    components: list[TemplateComponent] = []
    for raw in raw_components:
        if not isinstance(raw, dict) or raw.keys() != {"stat", "weight"}:
            raise RankingTemplateFileError(f"{where}: bad component {raw!r}")
        stat_key = raw["stat"]
        if stat_key not in rankable_stats:
            raise RankingTemplateFileError(
                f"{where}: {stat_key!r} is not an active team stat"
            )
        components.append(
            TemplateComponent(stat_key, _parse_weight(where, raw["weight"]))
        )
    stat_keys = [c.stat_key for c in components]
    if len(set(stat_keys)) != len(stat_keys):
        raise RankingTemplateFileError(f"{where}: a stat is listed twice")
    return RankingTemplate(key, title, description, tuple(components))


def parse_templates(document: object) -> list[RankingTemplate]:
    """Validate a decoded templates document and return its templates in order.

    Raises:
        RankingTemplateFileError: On a wrong version, a malformed entry, a
            duplicate key, an unknown or non-team stat, or a bad weight.
    """
    if not isinstance(document, dict):
        raise RankingTemplateFileError("the file must hold one object")
    if document.get("version") != FILE_FORMAT_VERSION:
        raise RankingTemplateFileError(
            f"unsupported file version {document.get('version')!r}; "
            f"expected {FILE_FORMAT_VERSION}"
        )
    entries = document.get("templates")
    if not isinstance(entries, list) or not entries:
        raise RankingTemplateFileError("'templates' must be a non-empty list")
    # Stat keys are checked against the definitions file, so no query is needed.
    rankable = frozenset(
        spec.key
        for spec in load_specs()
        if spec.entity == StatEntity.TEAM and not spec.deprecated
    )
    templates = [_parse_template(i, e, rankable) for i, e in enumerate(entries)]
    keys = [t.key for t in templates]
    if len(set(keys)) != len(keys):
        raise RankingTemplateFileError("duplicate template keys")
    return templates


@lru_cache(maxsize=4)
def _load_validated(path: Path, mtime_ns: int) -> tuple[RankingTemplate, ...]:
    """Parse the file once per ``(path, mtime_ns)``, so an edit is re-read."""
    document: object = json.loads(path.read_text(encoding="utf-8"))
    return tuple(parse_templates(document))


def load_templates(path: Path = DEFAULT_PATH) -> list[RankingTemplate]:
    """Read and validate the templates file at ``path``.

    Raises:
        RankingTemplateFileError: If the file cannot be read or is invalid.
    """
    try:
        return list(_load_validated(path, path.stat().st_mtime_ns))
    except (OSError, json.JSONDecodeError) as error:
        raise RankingTemplateFileError(f"cannot read {path.name}: {error}") from error


def get_template(key: str, path: Path = DEFAULT_PATH) -> RankingTemplate:
    """Return the template with ``key``.

    Raises:
        UnknownTemplateError: If there is none.
    """
    for template in load_templates(path):
        if template.key == key:
            return template
    raise UnknownTemplateError(key)


@transaction.atomic
def create_from_template(
    owner: User,
    key: str,
    *,
    title: str | None = None,
    path: Path = DEFAULT_PATH,
) -> RankingConfig:
    """Create a ranking owned by ``owner`` from the template ``key``.

    The copy has default options (current season, FBS, z-score), is link-only,
    and keeps no link to the template, so later template edits never touch it.

    Args:
        owner: The user who will own the copy.
        key: The template's key.
        title: A title for the copy; the template's title by default.
        path: The templates file, for tests.

    Raises:
        UnknownTemplateError: If no template has ``key``.
        MissingStatDefinitionsError: If a stat is not in the database yet.
    """
    template = get_template(key, path)
    stats = StatDefinition.objects.in_bulk(
        [c.stat_key for c in template.components], field_name="key"
    )
    missing = sorted({c.stat_key for c in template.components} - stats.keys())
    if missing:
        raise MissingStatDefinitionsError(f"stat definitions not seeded: {missing}")
    config = RankingConfig.objects.create(owner=owner, title=title or template.title)
    # The component signal refreshes the hash on each save.
    for component in template.components:
        RankingComponent.objects.create(
            config=config, stat=stats[component.stat_key], weight=component.weight
        )
    config.refresh_from_db()
    logger.info("Ranking %s created from template %s", config.pk, key)
    return config
