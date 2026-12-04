"""Tests for the starter ranking templates and "start from template"."""

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from accounts.tests.factories import UserFactory
from rankings.models import RankingConfig
from rankings.services.ranking_templates import (
    MissingStatDefinitionsError,
    RankingTemplateFileError,
    UnknownTemplateError,
    create_from_template,
    get_template,
    load_templates,
    parse_templates,
)
from stats.models import StatDefinition
from stats.services.seed_stat_definitions import seed_stat_definitions

# Validation reads the stat definitions file, whose checks use the database.
pytestmark = pytest.mark.django_db


def _document(**overrides: object) -> dict[str, Any]:
    """Return a valid one-template document, with ``overrides`` on the template."""
    template: dict[str, Any] = {
        "key": "t",
        "title": "T",
        "description": "d",
        "components": [{"stat": "team.off_ppa", "weight": "1"}],
    }
    template.update(overrides)
    return {"version": 1, "templates": [template]}


def test_shipped_file_is_valid() -> None:
    """The versioned file parses, with the three starter templates."""
    keys = [t.key for t in load_templates()]
    assert keys == ["balanced_efficiency", "offense_first", "defense_first"]


@pytest.mark.parametrize(
    "document",
    [
        [],
        {"version": 2, "templates": []},
        {"version": 1, "templates": []},
        _document(components=[]),
        _document(components=[{"stat": "team.nope", "weight": "1"}]),
        _document(components=[{"stat": "player.passing_yards", "weight": "1"}]),
        _document(components=[{"stat": "team.off_ppa", "weight": "0"}]),
        _document(components=[{"stat": "team.off_ppa", "weight": "0.00001"}]),
        _document(components=[{"stat": "team.off_ppa", "weight": 1}]),
        _document(
            components=[
                {"stat": "team.off_ppa", "weight": "1"},
                {"stat": "team.off_ppa", "weight": "2"},
            ]
        ),
        _document(title=""),
        _document(extra="x"),
    ],
)
def test_invalid_documents_are_rejected(document: object) -> None:
    """Bad versions, stats, weights and shapes raise a clear error."""
    with pytest.raises(RankingTemplateFileError):
        parse_templates(document)


def test_duplicate_keys_are_rejected() -> None:
    """Two templates cannot share a key."""
    document = _document()
    document["templates"].append(document["templates"][0])
    with pytest.raises(RankingTemplateFileError, match="duplicate"):
        parse_templates(document)


def test_unreadable_file_is_an_error(tmp_path: Path) -> None:
    """A missing or non-JSON file raises the file error."""
    with pytest.raises(RankingTemplateFileError):
        load_templates(tmp_path / "missing.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{")
    with pytest.raises(RankingTemplateFileError):
        load_templates(bad)


def test_unknown_template() -> None:
    """Asking for a key that does not exist raises."""
    with pytest.raises(UnknownTemplateError):
        get_template("nope")


def test_create_from_template_makes_an_owned_copy() -> None:
    """The copy is owned, titled, weighted as the template says, and hashed."""
    seed_stat_definitions()
    user = UserFactory.create()
    template = get_template("offense_first")
    config = create_from_template(user, "offense_first")
    assert config.owner == user
    assert config.title == template.title
    assert config.forked_from is None
    assert config.config_hash
    weights = {c.stat.key: c.weight for c in config.components.select_related("stat")}
    assert weights == {c.stat_key: c.weight for c in template.components}


def test_custom_title_and_independent_copies() -> None:
    """Each call makes a new config with its own slug."""
    seed_stat_definitions()
    user = UserFactory.create()
    first = create_from_template(user, "balanced_efficiency", title="Mine")
    second = create_from_template(user, "balanced_efficiency")
    assert first.title == "Mine"
    assert first.slug != second.slug
    assert first.config_hash == second.config_hash


def test_template_edits_never_change_existing_copies(tmp_path: Path) -> None:
    """A copy made before a template edit keeps its original weights."""
    seed_stat_definitions()
    path = tmp_path / "templates.json"
    path.write_text(json.dumps(_document()))
    user = UserFactory.create()
    old = create_from_template(user, "t", path=path)
    old_hash = old.config_hash

    path.write_text(
        json.dumps(_document(components=[{"stat": "team.off_ppa", "weight": "5"}]))
    )
    new = create_from_template(user, "t", path=path)

    old = RankingConfig.objects.get(pk=old.pk)
    assert [c.weight for c in old.components.all()] == [Decimal(1)]
    assert old.config_hash == old_hash
    assert [c.weight for c in new.components.all()] == [Decimal(5)]


def test_unseeded_stats_leave_nothing_behind() -> None:
    """Without seeded stats the call fails before it creates a config."""
    assert not StatDefinition.objects.exists()
    with pytest.raises(MissingStatDefinitionsError):
        create_from_template(UserFactory.create(), "offense_first")
    assert not RankingConfig.objects.exists()
