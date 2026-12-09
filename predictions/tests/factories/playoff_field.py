"""Factories for playoff fields and their seeds."""

from datetime import UTC, datetime

import factory
from factory.django import DjangoModelFactory

from predictions.models import PlayoffField, PlayoffSeed
from stats.tests.factories import SeasonFactory, TeamSeasonFactory


class PlayoffFieldFactory(DjangoModelFactory[PlayoffField]):
    """Build an empty 12-team field for a new season."""

    class Meta:
        """Factory options."""

        model = PlayoffField

    season = factory.SubFactory(SeasonFactory)
    format_slug = "cfp-12"
    lock_at = datetime(2031, 12, 20, 17, 0, tzinfo=UTC)


class PlayoffSeedFactory(DjangoModelFactory[PlayoffSeed]):
    """Build seed 1 of a new field, for a team of the field's season."""

    class Meta:
        """Factory options."""

        model = PlayoffSeed

    field = factory.SubFactory(PlayoffFieldFactory)
    seed = factory.Sequence(lambda n: n % 12 + 1)
    team_season = factory.SubFactory(
        TeamSeasonFactory, season=factory.SelfAttribute("..field.season")
    )
