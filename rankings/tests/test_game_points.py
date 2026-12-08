"""Tests for game-points rankings against the warehouse: games, cutoffs, results."""

from decimal import Decimal

import pytest

from accounts.tests.factories import UserFactory
from rankings.models import Aggregation, Comparison, RuleKind
from rankings.services.config_hash import compute_config_hash
from rankings.services.forking import fork_ranking
from rankings.services.game_points import compute_points_ranking, load_team_games
from rankings.services.ranking_results import build_results
from rankings.tests.factories import PointsRuleFactory
from rankings.tests.support_points import (
    SEASON,
    YARDS,
    World,
    kickoff,
    play,
    points_config,
)
from stats.models import StatDefinition
from stats.tests.factories import GameFactory, PollEntryFactory, PollFactory

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]


def test_wins_rank_teams(points_world: World) -> None:
    """Teams are ranked by the points their games earned."""
    play(points_world, "Alpha", "Bravo", (30, 10))
    play(points_world, "Alpha", "Charlie", (20, 10), week=2)
    play(points_world, "Bravo", "Charlie", (7, 3), week=2)
    config = points_config(points_world, aggregation=Aggregation.TOTAL)
    scores = compute_points_ranking(config).result.scores
    names = {ts.team_id: n for n, ts in points_world.teams.items()}
    assert [(names[s.team_id], s.composite) for s in scores] == [
        ("Alpha", 6.0),
        ("Bravo", 3.0),
        ("Charlie", 0.0),
    ]


def test_stat_rules_and_missing_box_scores(points_world: World) -> None:
    """Stat rules use both teams' values; a game without them earns nothing."""
    play(points_world, "Alpha", "Bravo", (10, 20), yards=(450, 300))
    play(points_world, "Alpha", "Charlie", (10, 20), week=2)  # no box score
    config = points_config(points_world, aggregation=Aggregation.TOTAL)
    stat = StatDefinition.objects.get(key=YARDS)
    PointsRuleFactory.create(
        config=config,
        kind=RuleKind.STAT_VS_OPPONENT,
        stat=stat,
        comparison=Comparison.MORE,
        points=Decimal(2),
    )
    scores = {
        s.team_id: s.composite for s in compute_points_ranking(config).result.scores
    }
    # Alpha out-gained Bravo (+2) but lost both games; Bravo and Charlie won.
    assert scores[points_world.teams["Alpha"].team_id] == 2.0
    assert scores[points_world.teams["Bravo"].team_id] == 3.0
    assert scores[points_world.teams["Charlie"].team_id] == 3.0


def test_only_cohort_teams_ranked_and_only_played_games_count(
    points_world: World,
) -> None:
    """FCS teams are not ranked; cancelled, unplayed and unscored games are skipped."""
    play(points_world, "Alpha", "Delta", (30, 0))
    play(points_world, "Bravo", "Alpha", (10, 0), week=2, cancelled=True)
    play(points_world, "Bravo", "Alpha", (10, 0), week=3, completed=False)
    GameFactory.create(
        season=points_world.season,
        week=4,
        start_date=kickoff(4),
        home_team_season=points_world.teams["Bravo"],
        away_team_season=points_world.teams["Alpha"],
        completed=True,
    )
    config = points_config(points_world, aggregation=Aggregation.TOTAL)
    scores = compute_points_ranking(config).result.scores
    assert [(s.team_id, s.composite) for s in scores] == [
        (points_world.teams["Alpha"].team_id, 3.0)
    ]
    with_fcs = points_config(
        points_world, aggregation=Aggregation.TOTAL, cohort="fbs_fcs"
    )
    ids = {s.team_id for s in compute_points_ranking(with_fcs).result.scores}
    assert points_world.teams["Delta"].team_id in ids


def test_bye_week_does_not_count_as_a_game(points_world: World) -> None:
    """A team that sat out a week is averaged over the games it played."""
    play(points_world, "Alpha", "Bravo", (30, 10))
    play(
        points_world, "Alpha", "Charlie", (30, 10), week=3
    )  # Bravo had a bye in week 3
    config = points_config(points_world)  # per game
    scores = {
        s.team_id: s.composite for s in compute_points_ranking(config).result.scores
    }
    assert scores[points_world.teams["Alpha"].team_id] == 3.0
    assert scores[points_world.teams["Bravo"].team_id] == 0.0


def test_cutoff_never_looks_ahead(points_world: World) -> None:
    """No game at or after the cutoff changes a score, and unscheduled games never count."""
    play(points_world, "Alpha", "Bravo", (30, 10), week=1)
    config = points_config(points_world, aggregation=Aggregation.TOTAL)
    before = compute_points_ranking(config, kickoff(2), use_cache=False)
    # Games at the cutoff, after it, and with no date, plus a big result.
    play(points_world, "Bravo", "Alpha", (50, 0), week=2)
    play(points_world, "Bravo", "Alpha", (50, 0), week=3)
    play(points_world, "Bravo", "Charlie", (50, 0), week=4, start_date=None)
    after = compute_points_ranking(config, kickoff(2), use_cache=False)
    assert after.result == before.result
    assert after.games_counted == before.games_counted == 1
    # Without a cutoff every completed game counts, dated or not.
    games, count = load_team_games(config, SEASON, [], None)
    assert count == 4
    assert len(games) == 8


def test_cache_follows_the_scheme(points_world: World) -> None:
    """Editing the rules changes the hash, so a stale result is never served."""
    play(points_world, "Alpha", "Bravo", (30, 10))
    config = points_config(points_world, aggregation=Aggregation.TOTAL)
    first = compute_points_ranking(config)
    assert compute_points_ranking(config) == first
    old_hash = config.config_hash
    PointsRuleFactory.create(config=config, kind=RuleKind.LOSS, points=Decimal(-1))
    config.save()
    assert config.config_hash != old_hash
    scores = compute_points_ranking(config).result.scores
    assert scores[-1].composite == -1.0


def test_hash_ignores_rule_order_and_title(points_world: World) -> None:
    """The hash covers the rules and options, not their order or the title."""
    config = points_config(points_world)
    PointsRuleFactory.create(config=config, kind=RuleKind.LOSS, points=Decimal(-1))
    config.save()
    reordered = compute_config_hash(config)
    config.points_rules.update(position=0)
    config.title = "Another title"
    assert compute_config_hash(config) == reordered
    config.aggregation = Aggregation.TOTAL
    assert compute_config_hash(config) != reordered


def test_fork_copies_rules(points_world: World) -> None:
    """A fork keeps the rules, the aggregation and therefore the hash."""
    source = points_config(points_world, aggregation=Aggregation.TOTAL)
    other = UserFactory.create()
    fork = fork_ranking(other, source)
    assert fork.is_points
    assert fork.aggregation == Aggregation.TOTAL
    assert fork.points_rules.count() == 1
    assert fork.config_hash == source.config_hash


def test_results_compare_with_polls_and_as_of(points_world: World) -> None:
    """The results page ranks the season so far, and as of an earlier poll week."""
    play(points_world, "Alpha", "Bravo", (30, 10), week=1)
    play(points_world, "Bravo", "Charlie", (30, 10), week=2)
    play(points_world, "Bravo", "Alpha", (30, 10), week=3)
    for week in (1, 2, 3):
        poll = PollFactory.create(season=points_world.season, week=week, poll_type="ap")
        PollEntryFactory.create(
            poll=poll, team_season=points_world.teams["Alpha"], rank=1
        )
    config = points_config(points_world, aggregation=Aggregation.TOTAL)
    latest = build_results(config)
    assert [(r.team, r.rank) for r in latest.rows] == [
        ("Bravo", 1),
        ("Alpha", 2),
        ("Charlie", 3),
    ]
    assert latest.as_of is None
    assert [c.label for c in latest.components] == ["Win the game"]
    assert "owner's rules" in latest.basis
    early = build_results(config, "1")
    assert early.as_of is not None
    # Week 1's cutoff is its first kickoff: no earlier game, so nobody is ranked.
    assert early.rows == ()
    # Week 3's cutoff leaves out the week 3 game: Alpha and Bravo have a win each.
    mid = build_results(config, "2")
    assert mid.as_of is not None
    assert mid.as_of.games_counted == 1
    assert next(r.team for r in mid.rows) == "Alpha"
