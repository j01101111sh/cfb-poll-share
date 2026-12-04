"""Load and validate the versioned file that defines every stat."""

import json
import logging
from collections import Counter
from dataclasses import dataclass, fields
from functools import lru_cache
from pathlib import Path
from typing import Any

from django.core.exceptions import ValidationError

from stats.models import StatDefinition

logger = logging.getLogger(__name__)

# The file's format version. Bump it when the shape of an entry changes.
FILE_FORMAT_VERSION = 1

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "data" / "stat_definitions.json"


class StatDefinitionFileError(ValueError):
    """The definitions file is missing, malformed or inconsistent."""


@dataclass(frozen=True, slots=True)
class StatDefinitionSpec:
    """One entry of the definitions file, which maps one to one to a model row."""

    key: str
    label: str
    short_label: str
    entity: str
    category: str
    unit: str
    higher_is_better: bool
    source_endpoint: str
    source_field: str
    decimals: int
    sample_basis: str
    default_qualifier_minimum: int | None
    applicable_positions: tuple[str, ...]
    family: str
    is_rate: bool
    is_derived: bool
    deprecated: bool

    def model_fields(self) -> dict[str, Any]:
        """Return the values as keyword arguments for ``StatDefinition``."""
        values: dict[str, Any] = {
            field.name: getattr(self, field.name) for field in fields(self)
        }
        values["applicable_positions"] = list(self.applicable_positions)
        return values


# The value types each entry field must have. A bool is not accepted as an int.
_FIELD_TYPES: dict[str, type | tuple[type, ...]] = {
    "key": str,
    "label": str,
    "short_label": str,
    "entity": str,
    "category": str,
    "unit": str,
    "higher_is_better": bool,
    "source_endpoint": str,
    "source_field": str,
    "decimals": int,
    "sample_basis": str,
    "default_qualifier_minimum": (int, type(None)),
    "applicable_positions": list,
    "family": str,
    "is_rate": bool,
    "is_derived": bool,
    "deprecated": bool,
}


def _parse_entry(index: int, entry: object) -> StatDefinitionSpec:
    """Check one raw entry's fields and types and return it as a spec."""
    where = f"entry {index}"
    if not isinstance(entry, dict):
        raise StatDefinitionFileError(f"{where} is not an object")
    where = f"entry {index} ({entry.get('key', '?')})"
    missing = sorted(_FIELD_TYPES.keys() - entry.keys())
    extra = sorted(entry.keys() - _FIELD_TYPES.keys())
    if missing or extra:
        raise StatDefinitionFileError(
            f"{where}: missing fields {missing}, unknown fields {extra}"
        )
    for name, expected in _FIELD_TYPES.items():
        value = entry[name]
        wrong_bool = isinstance(value, bool) and expected is not bool
        if not isinstance(value, expected) or wrong_bool:
            raise StatDefinitionFileError(f"{where}: {name} has the wrong type")
    positions = entry["applicable_positions"]
    if not all(isinstance(position, str) for position in positions):
        raise StatDefinitionFileError(f"{where}: positions must be strings")
    values: dict[str, Any] = {**entry, "applicable_positions": tuple(positions)}
    return StatDefinitionSpec(**values)


def _validate_spec(spec: StatDefinitionSpec) -> None:
    """Run the model's own validation on an unsaved row for ``spec``."""
    row = StatDefinition(**spec.model_fields())
    try:
        # Uniqueness is checked across the whole file instead, without queries.
        row.full_clean(validate_unique=False)
    except ValidationError as error:
        raise StatDefinitionFileError(f"{spec.key}: {error.message_dict}") from error


def parse_specs(document: object) -> list[StatDefinitionSpec]:
    """Validate a decoded definitions document and return its specs in order.

    Raises:
        StatDefinitionFileError: On a wrong version, a malformed entry, a
            duplicate key, or two stats reading the same source field.
    """
    if not isinstance(document, dict):
        raise StatDefinitionFileError("the file must hold one object")
    if document.get("version") != FILE_FORMAT_VERSION:
        raise StatDefinitionFileError(
            f"unsupported file version {document.get('version')!r}; "
            f"expected {FILE_FORMAT_VERSION}"
        )
    entries = document.get("definitions")
    if not isinstance(entries, list) or not entries:
        raise StatDefinitionFileError("'definitions' must be a non-empty list")

    specs = [_parse_entry(index, entry) for index, entry in enumerate(entries)]
    for spec in specs:
        _validate_spec(spec)

    duplicate_keys = sorted(
        k for k, n in Counter(s.key for s in specs).items() if n > 1
    )
    if duplicate_keys:
        raise StatDefinitionFileError(f"duplicate keys: {duplicate_keys}")
    sources = Counter(
        (spec.entity, spec.source_endpoint, spec.source_field)
        for spec in specs
        if spec.source_endpoint
    )
    shared = sorted(source for source, count in sources.items() if count > 1)
    if shared:
        raise StatDefinitionFileError(
            f"several stats read the same source field: {shared}"
        )
    return specs


@lru_cache(maxsize=8)
def _load_validated(path: Path, mtime_ns: int) -> tuple[StatDefinitionSpec, ...]:
    """Parse and validate the file once per ``(path, mtime_ns)``.

    Validation builds a model instance per entry and runs its constraint
    checks, which takes a few hundred milliseconds for the whole file. The
    modification time is part of the key, so an edited file is read again.
    """
    document: object = json.loads(path.read_text(encoding="utf-8"))
    return tuple(parse_specs(document))


def load_specs(path: Path = DEFAULT_PATH) -> list[StatDefinitionSpec]:
    """Read and validate the definitions file at ``path``.

    The result is cached until the file changes; each call returns a new list.

    Raises:
        StatDefinitionFileError: If the file cannot be read or is invalid.
    """
    try:
        return list(_load_validated(path, path.stat().st_mtime_ns))
    except (OSError, json.JSONDecodeError) as error:
        raise StatDefinitionFileError(f"cannot read {path.name}: {error}") from error
