"""Tests for the builder preview's agreement with the polls (#598)."""

import pytest

from rankings.services.builder import build_preview, parse_rows
from rankings.services.poll_agreement import poll_agreement
from rankings.services.scoring import ScoringResult, TeamScore
from rankings.tests.support_results import SEASON, build_ranking
from stats.models import PollType
from stats.tests.factories import PollEntryFactory, PollFactory

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]


def _result(order: list[int]) -> ScoringResult:
    """Return a result placing the given team ids in order."""
    scores = tuple(
        TeamScore(team_id=team, composite=float(-i), rank=i, contributions={})
        for i, team in enumerate(order, start=1)
    )
    return ScoringResult(scores=scores, weights={})


def test_no_poll_means_no_agreement() -> None:
    """A season without polls shows nothing."""
    fixture = build_ranking()
    ids = [ts.team_id for ts in fixture.teams.values()]
    assert poll_agreement(_result(ids), SEASON) == ()


def test_identical_order_is_perfect_agreement() -> None:
    """The same order gives correlation 1 and a full top-25 overlap."""
    fixture = build_ranking()
    poll = PollFactory.create(season=fixture.config.season, poll_type=PollType.AP)
    order = ["Alpha", "Bravo", "Charlie"]
    for rank, name in enumerate(order, start=1):
        PollEntryFactory.create(poll=poll, team_season=fixture.teams[name], rank=rank)
    ids = [fixture.teams[name].team_id for name in order]
    (row,) = poll_agreement(_result(ids), SEASON)
    assert row.spearman == pytest.approx(1.0)
    assert row.top_overlap == row.top_size == 3
    assert row.poll


def test_reversed_order_is_negative_agreement() -> None:
    """A reversed order gives correlation -1."""
    fixture = build_ranking()
    poll = PollFactory.create(season=fixture.config.season, poll_type=PollType.AP)
    for rank, name in enumerate(["Alpha", "Bravo", "Charlie"], start=1):
        PollEntryFactory.create(poll=poll, team_season=fixture.teams[name], rank=rank)
    ids = [fixture.teams[n].team_id for n in ("Charlie", "Bravo", "Alpha")]
    (row,) = poll_agreement(_result(ids), SEASON)
    assert row.spearman == pytest.approx(-1.0)


def test_the_preview_carries_the_agreement() -> None:
    """build_preview fills in the agreement from the latest poll."""
    fixture = build_ranking()
    poll = PollFactory.create(season=fixture.config.season, poll_type=PollType.AP)
    for rank, name in enumerate(["Alpha", "Bravo", "Charlie"], start=1):
        PollEntryFactory.create(poll=poll, team_season=fixture.teams[name], rank=rank)
    rows = parse_rows(["team.pts_test", "team.allowed_test"], ["1", "1"])
    preview = build_preview(fixture.config, rows)
    assert len(preview.agreement) == 1
    assert preview.agreement[0].spearman == pytest.approx(1.0)
