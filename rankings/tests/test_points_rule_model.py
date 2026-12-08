"""Tests for the rules a game-points scheme is made of."""

from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError

from rankings.models import Comparison, PointsRule, RuleKind
from rankings.tests.factories import PointsRuleFactory
from stats.tests.factories import StatDefinitionFactory

pytestmark = pytest.mark.django_db


def test_valid_rules_pass() -> None:
    """Each kind passes when it carries exactly the fields it needs."""
    stat = StatDefinitionFactory.create()
    PointsRuleFactory.build(kind=RuleKind.LOSS, points=Decimal(-1)).full_clean(
        exclude=["config"]
    )
    PointsRuleFactory.build(
        kind=RuleKind.STAT_THRESHOLD,
        stat=stat,
        comparison=Comparison.AT_MOST,
        threshold=10,
    ).full_clean(exclude=["config"])
    PointsRuleFactory.build(
        kind=RuleKind.STAT_VS_OPPONENT, stat=stat, comparison=Comparison.FEWER
    ).full_clean(exclude=["config"])
    PointsRuleFactory.build(kind=RuleKind.MARGIN_BAND, margin_max=0).full_clean(
        exclude=["config"]
    )
    assert str(PointsRuleFactory.build(points=Decimal(3))) == "win (+3)"


@pytest.mark.parametrize(
    ("fields", "field"),
    [
        (
            {"kind": RuleKind.STAT_THRESHOLD, "comparison": "gte", "threshold": 1},
            "stat",
        ),
        ({"kind": RuleKind.WIN, "threshold": 5}, "threshold"),
        ({"kind": RuleKind.WIN, "comparison": "gte"}, "comparison"),
        ({"kind": RuleKind.MARGIN_BAND}, "margin_min"),
        (
            {"kind": RuleKind.MARGIN_BAND, "margin_min": 5, "margin_max": 5},
            "margin_max",
        ),
        ({"kind": RuleKind.WIN, "margin_min": 5}, "margin_min"),
        ({"kind": RuleKind.WIN, "points": Decimal(5000)}, "points"),
    ],
)
def test_invalid_rules_fail(fields: dict[str, object], field: str) -> None:
    """A rule missing what its kind needs, or carrying what it must not, fails."""
    rule = PointsRuleFactory.build(**fields)
    with pytest.raises(ValidationError) as error:
        rule.full_clean(exclude=["config"])
    assert field in error.value.message_dict


def test_stat_rule_needs_matching_comparison_and_team_stat() -> None:
    """A level rule cannot compare with the opponent, and player stats are refused."""
    stat = StatDefinitionFactory.create()
    rule = PointsRuleFactory.build(
        kind=RuleKind.STAT_THRESHOLD, stat=stat, comparison="more", threshold=1
    )
    with pytest.raises(ValidationError) as error:
        rule.full_clean(exclude=["config"])
    assert "comparison" in error.value.message_dict
    player = StatDefinitionFactory.create(entity="player", key="player.x_test")
    rule = PointsRuleFactory.build(
        kind=RuleKind.STAT_THRESHOLD, stat=player, comparison="gte", threshold=1
    )
    with pytest.raises(ValidationError) as error:
        rule.full_clean(exclude=["config"])
    assert "stat" in error.value.message_dict
    assert PointsRule.objects.count() == 0
