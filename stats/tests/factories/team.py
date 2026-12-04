"""Factory for teams."""

import factory
from factory.django import DjangoModelFactory

from stats.models import Team


class TeamFactory(DjangoModelFactory[Team]):
    """Build a team with no logo downloaded."""

    class Meta:
        """Factory options."""

        model = Team

    cfbd_id = factory.Sequence(lambda n: 9_000_000 + n)
    school = factory.Sequence(lambda n: f"School {n}")
    mascot = "Mascots"
    abbreviation = factory.Sequence(lambda n: f"S{n}")
    color = "#aa0000"
    alternate_color = "#ffffff"
    alternate_names = factory.LazyFunction(list)
    logo_path = ""
