"""The builder's steps: problem routing, the share bar and the Review summary."""

import pytest

from rankings.forms.ranking_builder import RankingBuilderForm
from rankings.models import RankingConfig
from rankings.services.builder import add_percents, parse_rows
from rankings.services.builder_steps import (
    BASICS,
    GAMES,
    STATS,
    error_steps,
    first_step,
    recipe_summary,
    share_segments,
)
from stats.tests.factories.stat_definition import StatDefinitionFactory

pytestmark = pytest.mark.django_db


def test_problems_are_routed_to_their_step() -> None:
    """Form fields map to Basics or Games, row problems to Stats."""
    form = RankingBuilderForm(
        {"title": "", "recency_half_life_weeks": "99"}, instance=RankingConfig()
    )
    form.is_valid()
    steps = error_steps(form, ["Add at least one stat."])
    assert steps >= {BASICS, STATS, GAMES}
    assert first_step(steps, STATS) == BASICS
    assert first_step(set(), GAMES) == GAMES


def test_share_segments_follow_one_another() -> None:
    """Each segment starts where the last ended; a bad weight takes no room."""
    stats = StatDefinitionFactory.create_batch(3)
    rows = parse_rows([stat.key for stat in stats], ["3", "x", "1"])
    add_percents(rows)
    assert [(s.x, s.width) for s in share_segments(rows)] == [
        ("0.00", "75.00"),
        ("75.00", "0.00"),
        ("75.00", "25.00"),
    ]


def test_summary_lists_what_the_recipe_reads() -> None:
    """Choices show as their labels, and unread or unset options are left out."""
    stat = StatDefinitionFactory.create(label="Alpha")
    rows = parse_rows([stat.key], ["2"])
    add_percents(rows)
    form = RankingBuilderForm(
        {"title": "Mine", "cohort": "fbs", "prior_mode": "off", "prior_weight": "0.5"},
        instance=RankingConfig(),
    )
    summary = dict(recipe_summary(form, rows))
    assert summary["Stats"] == "Alpha 100%"
    assert summary["Prior-year stats"] == "Current season only"
    assert "Title" not in summary
    assert "Conference" not in summary
    assert not any("weight" in label.lower() for label in summary if label != "Stats")
