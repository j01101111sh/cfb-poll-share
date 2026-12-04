"""Tests for loading and validating the definitions file."""

import copy
import json
import os
from pathlib import Path
from typing import Any

import pytest

from stats.services.stat_definition_specs import (
    DEFAULT_PATH,
    StatDefinitionFileError,
    load_specs,
    parse_specs,
)

# Building a model instance for validation touches the database connection
# when a field's check needs it, so the whole module runs with database access.
pytestmark = pytest.mark.django_db


def _document() -> dict[str, Any]:
    """Return a fresh copy of the real definitions file's decoded JSON."""
    return json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))


def _small_document() -> dict[str, Any]:
    """Return a document with two valid entries, for tests that edit entries."""
    document = _document()
    document["definitions"] = copy.deepcopy(document["definitions"][:2])
    return document


def test_shipped_file_is_valid() -> None:
    """The committed file loads and has both teams and players."""
    specs = load_specs()
    assert len(specs) > 100
    assert {spec.entity for spec in specs} == {"team", "player"}


def test_shipped_file_has_unique_keys() -> None:
    """No key appears twice."""
    keys = [spec.key for spec in load_specs()]
    assert len(keys) == len(set(keys))


def test_unreadable_file_is_an_error(tmp_path: Path) -> None:
    """A missing or non-JSON file raises a clear error."""
    with pytest.raises(StatDefinitionFileError, match="cannot read"):
        load_specs(tmp_path / "missing.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(StatDefinitionFileError, match="cannot read"):
        load_specs(bad)


def test_load_is_cached_but_each_call_gets_its_own_list() -> None:
    """Repeated loads share the validated specs without sharing the list."""
    first = load_specs()
    first.pop()
    second = load_specs()
    assert len(second) == len(first) + 1
    assert second[0] is load_specs()[0]


def test_edited_file_is_read_again(tmp_path: Path) -> None:
    """A change to the file's modification time invalidates the cached specs."""
    path = tmp_path / "defs.json"
    document = _small_document()
    path.write_text(json.dumps(document), encoding="utf-8")
    assert len(load_specs(path)) == 2

    document["definitions"] = document["definitions"][:1]
    path.write_text(json.dumps(document), encoding="utf-8")
    # Force a new modification time, since two writes can share a timestamp.
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
    assert len(load_specs(path)) == 1


def test_non_object_document_is_an_error() -> None:
    """The top level must be an object."""
    with pytest.raises(StatDefinitionFileError, match="one object"):
        parse_specs([])


def test_wrong_version_is_an_error() -> None:
    """An unknown format version is refused."""
    document = _small_document()
    document["version"] = 99
    with pytest.raises(StatDefinitionFileError, match="version"):
        parse_specs(document)


@pytest.mark.parametrize("entries", [None, [], "x"])
def test_definitions_must_be_a_non_empty_list(entries: object) -> None:
    """An empty or missing list is refused."""
    with pytest.raises(StatDefinitionFileError, match="non-empty"):
        parse_specs({"version": 1, "definitions": entries})


def test_entry_must_be_an_object() -> None:
    """Each entry must be an object."""
    with pytest.raises(StatDefinitionFileError, match="not an object"):
        parse_specs({"version": 1, "definitions": ["x"]})


def test_missing_and_unknown_fields_are_errors() -> None:
    """An entry with a missing or extra field is refused."""
    document = _small_document()
    del document["definitions"][0]["label"]
    with pytest.raises(StatDefinitionFileError, match="missing fields"):
        parse_specs(document)
    document = _small_document()
    document["definitions"][0]["colour"] = "red"
    with pytest.raises(StatDefinitionFileError, match="unknown fields"):
        parse_specs(document)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("decimals", "2"),
        ("decimals", True),
        ("higher_is_better", 1),
        ("label", 5),
        ("default_qualifier_minimum", "10"),
        ("applicable_positions", "QB"),
        ("applicable_positions", [1]),
    ],
)
def test_wrong_types_are_errors(field: str, value: object) -> None:
    """Each field is type-checked, and a bool is not an int."""
    document = _small_document()
    document["definitions"][0][field] = value
    with pytest.raises(StatDefinitionFileError):
        parse_specs(document)


def test_model_validation_runs_on_each_entry() -> None:
    """An entry that breaks a model rule, such as the unit choices, is refused."""
    document = _small_document()
    document["definitions"][0]["unit"] = "furlongs"
    with pytest.raises(StatDefinitionFileError, match="unit"):
        parse_specs(document)


def test_duplicate_keys_are_errors() -> None:
    """Two entries with one key are refused."""
    document = _small_document()
    document["definitions"][1]["key"] = document["definitions"][0]["key"]
    document["definitions"][1]["source_field"] = "somethingElse"
    with pytest.raises(StatDefinitionFileError, match="duplicate keys"):
        parse_specs(document)


def test_shared_source_field_is_an_error() -> None:
    """Two stats may not read the same endpoint field."""
    document = _small_document()
    first, second = document["definitions"]
    second["entity"] = first["entity"]
    second["source_endpoint"] = first["source_endpoint"]
    second["source_field"] = first["source_field"]
    with pytest.raises(StatDefinitionFileError, match="same source field"):
        parse_specs(document)


def test_derived_stats_do_not_count_as_sharing_a_source() -> None:
    """Derived stats have no source, so several may be empty."""
    derived = [spec for spec in load_specs() if spec.is_derived]
    assert len(derived) > 1
    assert all(spec.source_endpoint == "" for spec in derived)


def test_spec_converts_to_model_fields() -> None:
    """Positions become a list, which is what the model stores."""
    spec = next(s for s in load_specs() if s.key == "player.passing_yards")
    assert spec.model_fields()["applicable_positions"] == ["QB"]
