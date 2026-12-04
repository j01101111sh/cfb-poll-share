"""Factory for stat definitions."""

import factory
from factory.django import DjangoModelFactory

from stats.models import StatDefinition, StatEntity


class StatDefinitionFactory(DjangoModelFactory[StatDefinition]):
    """Build a synced team count stat where more is better.

    Pass ``entity="player"`` with a ``player.`` key for a player stat, or
    ``is_derived=True`` with empty source fields for a derived one.
    """

    class Meta:
        """Factory options."""

        model = StatDefinition

    key = factory.Sequence(lambda n: f"team.test_stat_{n}")
    label = factory.Sequence(lambda n: f"Test stat {n}")
    short_label = factory.Sequence(lambda n: f"T{n}")
    entity = StatEntity.TEAM
    category = "general"
    unit = "count"
    higher_is_better = True
    source_endpoint = "stats/season"
    source_field = factory.Sequence(lambda n: f"testStat{n}")
    decimals = 0
    sample_basis = "none"
    default_qualifier_minimum = None
    applicable_positions = factory.LazyFunction(list)
    family = ""
    is_rate = False
    is_derived = False
    deprecated = False
