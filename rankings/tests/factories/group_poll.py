"""Factories for the Group Poll models."""

import factory
from factory.django import DjangoModelFactory

from accounts.tests.factories import UserFactory
from rankings.models import (
    GroupPollBallot,
    GroupPollEntry,
    GroupPollPick,
    GroupPollRelease,
)
from stats.tests.factories import SeasonFactory, TeamSeasonFactory


class GroupPollReleaseFactory(DjangoModelFactory[GroupPollRelease]):
    """Build a regular-season week 1 release."""

    class Meta:
        """Factory options."""

        model = GroupPollRelease

    season = factory.SubFactory(SeasonFactory)
    season_type = "regular"
    week = 1


class GroupPollBallotFactory(DjangoModelFactory[GroupPollBallot]):
    """Build a stored ballot for a new voter."""

    class Meta:
        """Factory options."""

        model = GroupPollBallot

    release = factory.SubFactory(GroupPollReleaseFactory)
    voter = factory.SubFactory(UserFactory)
    voter_name = factory.SelfAttribute("voter.username")
    ranking_title = "My ballot"


class GroupPollPickFactory(DjangoModelFactory[GroupPollPick]):
    """Build a first-place pick for a team in the release's season."""

    class Meta:
        """Factory options."""

        model = GroupPollPick

    ballot = factory.SubFactory(GroupPollBallotFactory)
    team_season = factory.SubFactory(
        TeamSeasonFactory, season=factory.SelfAttribute("..ballot.release.season")
    )
    rank = 1


class GroupPollEntryFactory(DjangoModelFactory[GroupPollEntry]):
    """Build a first-place entry for a team in the release's season."""

    class Meta:
        """Factory options."""

        model = GroupPollEntry

    release = factory.SubFactory(GroupPollReleaseFactory)
    team_season = factory.SubFactory(
        TeamSeasonFactory, season=factory.SelfAttribute("..release.season")
    )
    rank = 1
    points = 25
    first_place_votes = 1
    voters = 1
    high = 1
    low = 1
