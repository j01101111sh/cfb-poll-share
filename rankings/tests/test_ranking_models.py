"""Tests for ``RankingConfig`` and ``RankingComponent``."""

from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from accounts.tests.factories import UserFactory
from rankings.models import (
    Cohort,
    MissingPolicy,
    Normalization,
    RankingComponent,
    RankingConfig,
)
from rankings.services.config_hash import compute_config_hash
from rankings.tests.factories import RankingComponentFactory, RankingConfigFactory
from stats.tests.factories import (
    ConferenceFactory,
    SeasonFactory,
    StatDefinitionFactory,
)

pytestmark = pytest.mark.django_db


def test_defaults_and_str() -> None:
    """A new config is a link-only FBS z-score ranking of the current season."""
    config = RankingConfigFactory.create(title="My top 25")
    assert str(config) == "My top 25"
    assert config.season is None
    assert config.cohort == Cohort.FBS
    assert config.normalization == Normalization.ZSCORE
    assert config.missing_policy == MissingPolicy.EXCLUDE
    assert config.visibility == "link_only"


def test_slug_is_random_and_unique() -> None:
    """Slugs are 12 URL-safe characters and differ per config."""
    slugs = {RankingConfigFactory.create().slug for _ in range(5)}
    assert len(slugs) == 5
    assert all(len(slug) == 12 for slug in slugs)


def test_conference_cohort_needs_a_conference() -> None:
    """The database and ``clean`` both refuse a conference cohort without one."""
    with pytest.raises(ValidationError) as caught:
        RankingConfigFactory.build(cohort=Cohort.CONFERENCE).clean()
    assert "conference" in caught.value.message_dict
    with pytest.raises(IntegrityError), transaction.atomic():
        RankingConfigFactory.create(cohort=Cohort.CONFERENCE)


def test_other_cohorts_refuse_a_conference() -> None:
    """A conference only makes sense with the conference cohort."""
    conference = ConferenceFactory.create()
    with pytest.raises(ValidationError):
        RankingConfigFactory.build(conference=conference).clean()
    with pytest.raises(IntegrityError), transaction.atomic():
        RankingConfigFactory.create(conference=conference)
    RankingConfigFactory.create(cohort=Cohort.CONFERENCE, conference=conference)


def test_owner_deleted_keeps_the_ranking() -> None:
    """Deleting the owner leaves the ranking, with no owner."""
    owner = UserFactory.create()
    config = RankingConfigFactory.create(owner=owner)
    owner.delete()
    config.refresh_from_db()
    assert config.owner is None


def test_fork_link_survives_deleting_the_original() -> None:
    """A fork keeps existing, with no source, when the original is deleted."""
    original = RankingConfigFactory.create()
    fork = RankingConfigFactory.create(forked_from=original)
    assert list(original.forks.all()) == [fork]
    original.delete()
    fork.refresh_from_db()
    assert fork.forked_from is None


def test_component_is_unique_per_config_and_stat() -> None:
    """The same stat cannot appear twice in one ranking."""
    component = RankingComponentFactory.create()
    with pytest.raises(IntegrityError), transaction.atomic():
        RankingComponentFactory.create(config=component.config, stat=component.stat)


@pytest.mark.parametrize("weight", [Decimal(0), Decimal("-1")])
def test_weight_must_be_positive(weight: Decimal) -> None:
    """Zero and negative weights are refused by the database."""
    with pytest.raises(IntegrityError), transaction.atomic():
        RankingComponentFactory.create(weight=weight)


def test_component_refuses_player_stats() -> None:
    """A ranking ranks teams, so player stats fail validation."""
    stat = StatDefinitionFactory.create(key="player.x", entity="player")
    with pytest.raises(ValidationError) as caught:
        RankingComponentFactory.build(stat=stat).clean()
    assert "stat" in caught.value.message_dict


def test_deleting_the_config_deletes_components() -> None:
    """Components belong to their config."""
    component = RankingComponentFactory.create()
    component.config.delete()
    assert not RankingComponent.objects.exists()


# --- config_hash -----------------------------------------------------------


def _hash_of(config: RankingConfig) -> str:
    """Return the stored hash after reloading, as a reader would see it."""
    config.refresh_from_db()
    return config.config_hash


def test_hash_is_stored_and_matches_the_computed_value() -> None:
    """The stored hash equals a fresh computation."""
    config = RankingConfigFactory.create()
    RankingComponentFactory.create(config=config)
    assert _hash_of(config) == compute_config_hash(config)
    assert len(config.config_hash) == 64


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("normalization", Normalization.PERCENTILE),
        ("missing_policy", MissingPolicy.WORST),
        ("cohort", Cohort.FBS_FCS),
    ],
)
def test_hash_changes_with_each_option(field: str, value: str) -> None:
    """Every option that can change the result changes the hash."""
    config = RankingConfigFactory.create()
    before = _hash_of(config)
    setattr(config, field, value)
    config.save()
    assert _hash_of(config) != before


def test_hash_changes_with_season_and_conference() -> None:
    """The season and the conference both feed the hash."""
    config = RankingConfigFactory.create()
    before = _hash_of(config)
    config.season = SeasonFactory.create()
    config.save()
    with_season = _hash_of(config)
    assert with_season != before
    config.cohort = Cohort.CONFERENCE
    config.conference = ConferenceFactory.create()
    config.save()
    assert _hash_of(config) != with_season


def test_hash_ignores_presentation_fields() -> None:
    """Title, visibility and the fork link cannot change a result."""
    config = RankingConfigFactory.create()
    RankingComponentFactory.create(config=config)
    before = _hash_of(config)
    config.title = "Renamed"
    config.visibility = "instance_public"
    config.forked_from = RankingConfigFactory.create()
    config.save()
    assert _hash_of(config) == before


def test_hash_follows_component_changes() -> None:
    """Adding, reweighting and removing a component all change the hash."""
    config = RankingConfigFactory.create()
    empty = _hash_of(config)
    component = RankingComponentFactory.create(config=config)
    added = _hash_of(config)
    assert added != empty
    component.weight = Decimal(2)
    component.save()
    reweighted = _hash_of(config)
    assert reweighted not in {empty, added}
    config.components.all().delete()
    assert _hash_of(config) == empty


def test_hash_changes_when_polarity_flips() -> None:
    """A stat whose polarity changes can reorder teams, so the hash moves."""
    config = RankingConfigFactory.create()
    component = RankingComponentFactory.create(config=config)
    before = _hash_of(config)
    stat = component.stat
    stat.higher_is_better = not stat.higher_is_better
    stat.save()
    config.save()
    assert _hash_of(config) != before


def test_hash_ignores_component_order_and_weight_formatting() -> None:
    """Same recipe, built in a different order with 1 vs 1.0, hashes the same."""
    a, b = StatDefinitionFactory.create(), StatDefinitionFactory.create()
    first = RankingConfigFactory.create()
    RankingComponentFactory.create(config=first, stat=a, weight=Decimal(1))
    RankingComponentFactory.create(config=first, stat=b, weight=Decimal("2.5"))
    second = RankingConfigFactory.create()
    RankingComponentFactory.create(config=second, stat=b, weight=Decimal("2.5000"))
    RankingComponentFactory.create(config=second, stat=a, weight=Decimal("1.0"))
    assert _hash_of(first) == _hash_of(second)
