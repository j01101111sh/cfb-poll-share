"""Tests for the ``StatDefinition`` model's integrity rules."""

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from stats.models import StatDefinition
from stats.tests.factories import StatDefinitionFactory

pytestmark = pytest.mark.django_db


def test_factory_row_is_valid() -> None:
    """The factory's default row passes full validation."""
    StatDefinitionFactory.build().full_clean(validate_unique=False)


def test_str_is_the_key() -> None:
    """A definition is shown by its key."""
    assert str(StatDefinitionFactory.build(key="team.off_ppa")) == "team.off_ppa"


def test_key_must_be_unique() -> None:
    """Two rows cannot share a key."""
    StatDefinitionFactory.create(key="team.dup")
    with pytest.raises(IntegrityError), transaction.atomic():
        StatDefinitionFactory.create(key="team.dup")


@pytest.mark.parametrize("key", ["off_ppa", "Team.off_ppa", "team.Off", "team.", "x.y"])
def test_key_format_is_enforced(key: str) -> None:
    """Keys must read ``team.<snake_case>`` or ``player.<snake_case>``."""
    with pytest.raises(ValidationError) as caught:
        StatDefinitionFactory.build(key=key).full_clean(validate_unique=False)
    assert "key" in caught.value.message_dict


def test_key_prefix_must_match_entity() -> None:
    """A player key on a team stat is refused by the database."""
    with pytest.raises(IntegrityError), transaction.atomic():
        StatDefinitionFactory.create(key="player.x", entity="team")


def test_minimum_needs_a_sample_basis() -> None:
    """A qualifier minimum without a basis is refused by the database."""
    with pytest.raises(IntegrityError), transaction.atomic():
        StatDefinitionFactory.create(sample_basis="none", default_qualifier_minimum=5)


def test_synced_stat_needs_a_source() -> None:
    """A stat that is not derived must name its endpoint and field."""
    with pytest.raises(IntegrityError), transaction.atomic():
        StatDefinitionFactory.create(source_endpoint="", source_field="")


def test_derived_stat_has_no_source() -> None:
    """A derived stat must leave its source fields empty."""
    with pytest.raises(IntegrityError), transaction.atomic():
        StatDefinitionFactory.create(is_derived=True)
    derived = StatDefinitionFactory.create(
        is_derived=True, source_endpoint="", source_field=""
    )
    assert derived.is_derived


def test_decimals_are_capped() -> None:
    """More than four decimals is refused by validation and the database."""
    with pytest.raises(ValidationError):
        StatDefinitionFactory.build(decimals=5).full_clean(validate_unique=False)
    with pytest.raises(IntegrityError), transaction.atomic():
        StatDefinitionFactory.create(decimals=5)


def test_unknown_position_is_refused() -> None:
    """Positions must come from the known list."""
    row = StatDefinitionFactory.build(
        key="player.x", entity="player", applicable_positions=["QB", "ZZ"]
    )
    with pytest.raises(ValidationError) as caught:
        row.full_clean(validate_unique=False)
    assert "ZZ" in str(caught.value)


def test_team_stat_cannot_have_positions() -> None:
    """Positions only make sense for player stats."""
    row = StatDefinitionFactory.build(applicable_positions=["QB"])
    with pytest.raises(ValidationError):
        row.full_clean(validate_unique=False)


def test_positions_must_be_a_list_of_strings() -> None:
    """A malformed position list is a validation error, not a crash."""
    row = StatDefinitionFactory.build(applicable_positions="QB")
    with pytest.raises(ValidationError):
        row.full_clean(validate_unique=False)
    row = StatDefinitionFactory.build(applicable_positions=[1])
    with pytest.raises(ValidationError):
        row.full_clean(validate_unique=False)


def test_default_ordering() -> None:
    """Rows sort by entity, category, then key."""
    StatDefinitionFactory.create(key="team.b", category="passing")
    StatDefinitionFactory.create(key="team.a", category="passing")
    StatDefinitionFactory.create(key="team.c", category="general")
    keys = list(StatDefinition.objects.values_list("key", flat=True))
    assert keys == ["team.c", "team.a", "team.b"]
