"""Factories for hand-made brackets and their picks."""

import factory
from factory.django import DjangoModelFactory

from accounts.tests.factories import UserFactory
from predictions.models import HumanBracket, HumanBracketPick
from predictions.tests.factories.playoff_field import PlayoffFieldFactory
from stats.tests.factories import TeamSeasonFactory


class HumanBracketFactory(DjangoModelFactory[HumanBracket]):
    """Build a pick-less hand-made bracket for a new member and field."""

    class Meta:
        """Factory options."""

        model = HumanBracket

    owner = factory.SubFactory(UserFactory)
    field = factory.SubFactory(PlayoffFieldFactory)
    slug = factory.Sequence(lambda n: f"entry-{n}")
    name = factory.Sequence(lambda n: f"Entry {n}")


class HumanBracketPickFactory(DjangoModelFactory[HumanBracketPick]):
    """Build the pick of a team in the first-round game 5 v 12."""

    class Meta:
        """Factory options."""

        model = HumanBracketPick

    bracket = factory.SubFactory(HumanBracketFactory)
    slot = "r1-5v12"
    picked_team_season = factory.SubFactory(
        TeamSeasonFactory, season=factory.SelfAttribute("..bracket.field.season")
    )
