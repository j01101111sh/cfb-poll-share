"""Tests for game-points rule conditions and tiers, and that none looks ahead."""

import json
from datetime import timedelta
from decimal import Decimal

import pytest
from django.test import Client
from time_machine import TimeMachineFixture

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from predictions.services.classify import make_predictive
from predictions.services.team_scores import score_teams_as_of
from rankings.models import Aggregation, PointsRule, RankingConfig, RuleKind
from rankings.services.config_hash import compute_config_hash
from rankings.services.forking import fork_ranking
from rankings.services.game_points import (
    RuleSpec,
    compute_points_ranking,
    load_team_games,
    score_game_points,
)
from rankings.services.recipe_io import (
    RecipeImportError,
    import_recipe,
    parse_recipe_text,
    recipe_json,
)
from rankings.services.rule_conditions import RuleConditions
from rankings.services.rule_inputs import parse_conditions
from rankings.tests.factories import PointsRuleFactory
from rankings.tests.support_points import (
    SEASON,
    World,
    kickoff,
    play,
    points_config,
)
from stats.services.opponent_filter import SEC
from stats.tests.factories import ConferenceFactory, PollEntryFactory, PollFactory

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]


def _join(world: World, team: str, **fields: object) -> None:
    """Put a team in a new conference of the season."""
    row = world.teams[team]
    row.conference = ConferenceFactory.create(**fields)
    row.save()


def _leave(world: World, team: str) -> None:
    """Take a team out of every conference."""
    row = world.teams[team]
    row.conference = None
    row.save()


def _earned(
    world: World, rules: list[RuleSpec], cutoff_week: int = 20
) -> dict[str, float]:
    """Return each FBS team's total points under ``rules`` before a week."""
    config = points_config(world, aggregation=Aggregation.TOTAL)
    games, _count = load_team_games(
        config,
        SEASON,
        [],
        kickoff(cutoff_week),
        conditions=[r.conditions for r in rules],
    )
    names = {ts.team_id: name for name, ts in world.teams.items()}
    result = score_game_points(games, rules, Aggregation.TOTAL)
    return {names[s.team_id]: s.composite for s in result.scores}


def _win(points: float, tier: int | None = 1, **conditions: object) -> RuleSpec:
    """Return a tiered win rule with conditions."""
    return RuleSpec(
        kind=RuleKind.WIN,
        points=points,
        tier=tier,
        conditions=RuleConditions.from_dict(conditions),
    )


def test_example_winning_opponent_and_close_loss(points_world: World) -> None:
    """4 for beating a winning team, 2 otherwise, 1 for a close loss to a winner."""
    rules = [
        _win(4, winning_record=True),
        _win(2),
        RuleSpec(
            kind=RuleKind.LOSS,
            points=1,
            conditions=RuleConditions(winning_record=True, close_loss=8),
        ),
    ]
    play(points_world, "Bravo", "Delta", (20, 0), week=1)  # Bravo is now 1-0
    play(points_world, "Alpha", "Bravo", (21, 14), week=2)  # Alpha beats a winner
    play(points_world, "Charlie", "Bravo", (10, 40), week=3)  # Charlie: big loss
    play(points_world, "Charlie", "Alpha", (13, 21), week=4)  # close loss to 1-0 Alpha
    # Week 1: Bravo beat 0-0 Delta (+2). Week 2: Alpha +4.
    # Week 3: Bravo (1-1) beat 0-0 Charlie (+2). Week 4: Alpha beat 0-1 Charlie
    # (+2) and Charlie lost by 8 to a winning Alpha (+1).
    assert _earned(points_world, rules) == {
        "Alpha": 6.0,
        "Bravo": 4.0,
        "Charlie": 1.0,
    }


def test_example_power_4_opponent(points_world: World) -> None:
    """A win over a Power 4 team is worth more; a team with no conference is not."""
    _leave(points_world, "Charlie")
    _join(points_world, "Bravo", cfbd_id=SEC, name="SEC")
    play(points_world, "Alpha", "Bravo", (21, 14), week=1)
    play(points_world, "Alpha", "Charlie", (21, 14), week=2)
    rules = [_win(5, group="p4"), _win(2)]
    assert _earned(points_world, rules)["Alpha"] == 7.0
    assert _earned(points_world, [_win(1, group="g5")])["Alpha"] == 0.0


def test_group_of_five_named_conference_level_and_venue(points_world: World) -> None:
    """Each remaining fixed condition picks exactly its games."""
    _leave(points_world, "Charlie")
    _leave(points_world, "Delta")
    _join(points_world, "Bravo", name="Sun Belt")
    conference = points_world.teams["Bravo"].conference
    assert conference is not None
    play(points_world, "Alpha", "Bravo", (21, 14), week=1)  # home, G5 opponent
    play(points_world, "Delta", "Alpha", (0, 14), week=2)  # away, FCS opponent
    play(points_world, "Alpha", "Charlie", (21, 14), week=3, neutral_site=True)
    cases: list[dict[str, object]] = [
        {"group": "g5"},
        {"group": "conf", "conference": conference.pk},
        {"level": "fcs"},
        {"venue": "home"},
        {"venue": "away"},
        {"venue": "neutral"},
    ]
    for conditions in cases:
        rule = RuleSpec(
            kind=RuleKind.WIN,
            points=1,
            conditions=RuleConditions.from_dict(conditions),
        )
        assert _earned(points_world, [rule])["Alpha"] == 1.0, conditions


def test_record_ignores_later_results(points_world: World) -> None:
    """Results after a game, or at its kickoff, never change what it earned."""
    rules = [_win(4, winning_record=True), _win(2)]
    play(points_world, "Alpha", "Bravo", (21, 14), week=2)
    before = _earned(points_world, rules, cutoff_week=3)
    play(points_world, "Bravo", "Charlie", (30, 0), week=3)
    play(points_world, "Bravo", "Delta", (30, 0), week=2)  # same kickoff
    assert _earned(points_world, rules, cutoff_week=20)["Alpha"] == before["Alpha"]


def test_poll_rank_uses_the_poll_in_force(points_world: World) -> None:
    """A poll stored after kickoff is not used; one stored before is."""
    play(points_world, "Alpha", "Bravo", (21, 14), week=2)
    rules = [_win(1, tier=None, poll="ap", rank=10)]
    late = PollFactory.create(
        season=points_world.season,
        week=3,
        first_seen_at=kickoff(2) + timedelta(days=5),
    )
    PollEntryFactory.create(poll=late, team_season=points_world.teams["Bravo"], rank=1)
    assert _earned(points_world, rules)["Alpha"] == 0.0
    poll = PollFactory.create(
        season=points_world.season,
        week=2,
        first_seen_at=kickoff(2) - timedelta(days=5),
    )
    PollEntryFactory.create(poll=poll, team_season=points_world.teams["Bravo"], rank=9)
    assert _earned(points_world, rules)["Alpha"] == 1.0
    assert _earned(points_world, [_win(1, poll="ap", rank=8)])["Alpha"] == 0.0


def test_conference_strength_is_as_of_kickoff(
    points_world: World, time_machine: TimeMachineFixture
) -> None:
    """A later non-conference result does not change an earlier game's points."""
    # Strength counts only games that have kicked off by now.
    time_machine.move_to(kickoff(10), tick=False)
    _join(points_world, "Bravo", name="Strong")
    rules = [_win(1, strength="gte", strength_level=0.5)]
    play(points_world, "Bravo", "Charlie", (30, 0), week=1)
    play(points_world, "Alpha", "Bravo", (21, 14), week=2)
    assert _earned(points_world, rules)["Alpha"] == 1.0
    for week in (3, 4, 5):
        play(points_world, "Bravo", "Charlie", (0, 30), week=week)
    assert _earned(points_world, rules)["Alpha"] == 1.0


def _saved(world: World) -> RankingConfig:
    """Return a saved ranking with a two-rule tier: more for beating a winner."""
    config = points_config(world, aggregation=Aggregation.TOTAL)
    PointsRule.objects.filter(config=config).delete()
    for position, (points, winning) in enumerate(((4, True), (2, False))):
        PointsRuleFactory.create(
            config=config,
            position=position,
            tier=1,
            points=Decimal(points),
            opponent_winning_record=winning,
        )
    config.save()
    return config


def test_hash_covers_conditions_and_tier_order(points_world: World) -> None:
    """Conditions and tier order change the hash; a plain scheme keeps its old one."""
    plain = points_config(points_world)
    before = compute_config_hash(plain)
    config = _saved(points_world)
    tiered = compute_config_hash(config)
    first, second = config.points_rules.order_by("position")
    PointsRule.objects.filter(pk=first.pk).update(position=5)
    assert compute_config_hash(config) != tiered
    PointsRule.objects.filter(pk=first.pk).update(position=0)
    PointsRule.objects.filter(pk=second.pk).update(venue="home")
    assert compute_config_hash(config) != tiered
    assert compute_config_hash(plain) == before


def test_fork_and_recipe_keep_conditions(points_world: World) -> None:
    """A fork and an exported then imported recipe score like the source."""
    config = _saved(points_world)
    PointsRuleFactory.create(
        config=config,
        position=2,
        kind=RuleKind.LOSS,
        points=Decimal(1),
        opponent_group="conf",
        opponent_conference=ConferenceFactory.create(name="Sun Belt"),
        close_loss_margin=6,
    )
    PointsRuleFactory.create(
        config=config,
        position=3,
        points=Decimal(1),
        opponent_poll="ap",
        opponent_rank=10,
        opponent_strength="gte",
        opponent_strength_level=0.55,
        venue="away",
    )
    config.save()
    other = UserFactory.create()
    assert fork_ranking(other, config).config_hash == config.config_hash
    imported = import_recipe(other, parse_recipe_text(recipe_json(config)))
    assert imported.config_hash == config.config_hash


def test_locked_model_keeps_its_conditions(points_world: World) -> None:
    """Editing the ranking changes nothing in a model made from it."""
    play(points_world, "Bravo", "Delta", (20, 0), week=1)
    play(points_world, "Alpha", "Bravo", (21, 14), week=2)
    owner = UserFactory.create()
    config = _saved(points_world)
    config.owner = owner
    config.save()
    model = make_predictive(owner, config)
    scores = score_teams_as_of(model, SEASON, kickoff(3)).scores
    ids = {name: ts.team_id for name, ts in points_world.teams.items()}
    # Alpha beat a 1-0 team (4), Bravo beat a 0-0 team (2).
    assert scores[ids["Alpha"]].composite > scores[ids["Bravo"]].composite
    PointsRule.objects.filter(config=config).update(points=Decimal(9), venue="away")
    config.save()
    assert score_teams_as_of(model, SEASON, kickoff(3)).scores == scores
    play(points_world, "Charlie", "Bravo", (60, 0), week=3)
    assert score_teams_as_of(model, SEASON, kickoff(3)).scores == scores


def test_builder_saves_tiers_and_conditions(points_world: World) -> None:
    """The builder posts the examples, saves them and shows them in words."""
    owner = UserFactory.create()
    client = Client()
    client.login(username=owner.username, password=DEFAULT_PASSWORD)
    blank = ["", "", ""]
    data: dict[str, object] = {
        "title": "Tiered",
        "season": str(points_world.season.pk),
        "cohort": "fbs",
        "conference": "",
        "aggregation": "total",
        "visibility": "link_only",
        "rule_kind": ["win", "win", "loss"],
        "rule_stat": blank,
        "rule_comparison": blank,
        "rule_threshold": blank,
        "rule_min": blank,
        "rule_max": blank,
        "rule_points": ["4", "2", "0"],
        "rule_tier": ["1", "1", "1"],
        "rule_result": blank,
        "rule_record": ["winning", "", ""],
        "rule_opponent": blank,
        "rule_level": blank,
        "rule_poll": blank,
        "rule_rank": blank,
        "rule_strength": blank,
        "rule_strength_level": blank,
        "rule_venue": blank,
        "rule_close": ["", "", "close"],
        "rule_close_margin": ["", "", ""],
        "action": "save",
    }
    response = client.post("/rankings/new/points/", data)
    assert response.status_code == 302
    config = RankingConfig.objects.get(title="Tiered")
    first, _second, third = config.points_rules.order_by("position")
    assert first.opponent_winning_record
    assert third.close_loss_margin == 8
    page = client.get(f"/r/{config.slug}/", {"tab": "recipe"}).content.decode()
    assert "Tier 1: Win the game, opponent has a winning record" in page
    edit = client.get(f"/rankings/{config.slug}/points/").content.decode()
    assert "Tier and conditions" in edit
    assert compute_points_ranking(config).result.scores == ()


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"rule_poll": "ap"}, "rank"),
        ({"rule_strength": "gte", "rule_strength_level": "nan"}, "level from 0 to 1"),
        ({"rule_close": "close"}, "cannot also be a close loss"),
        ({"rule_opponent": "c:999999"}, "conference from the list"),
        ({"rule_tier": "99"}, "Tier"),
    ],
)
def test_bad_conditions_are_reported(change: dict[str, str], message: str) -> None:
    """A condition that cannot work is named, not silently dropped."""
    _tier, _conditions, problems = parse_conditions(change, "win", {})
    assert any(message in problem for problem in problems)


@pytest.mark.parametrize(
    "conditions",
    [
        {"venue": "hom"},
        {"level": "FBS"},
        {"rank": 10},
        {"strength_level": 0.5},
        {"strength": "gte", "strength_level": None},
        {"group": "p5"},
    ],
)
def test_recipe_import_refuses_conditions_it_would_ignore(
    points_world: World, conditions: dict[str, object]
) -> None:
    """A condition that would be dropped stops the import."""
    document = json.loads(recipe_json(_saved(points_world)))
    document["rules"][0]["conditions"] = conditions
    with pytest.raises(RecipeImportError):
        import_recipe(UserFactory.create(), document)
