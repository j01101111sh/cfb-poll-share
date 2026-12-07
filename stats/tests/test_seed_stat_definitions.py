"""Tests for seeding stat definitions, including polarity and idempotence."""

from dataclasses import replace
from io import StringIO

import pytest
from django.core.management import call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext

from stats.models import StatDefinition, StatUnit
from stats.services.seed_stat_definitions import seed_stat_definitions
from stats.services.stat_definition_specs import load_specs
from stats.services.stat_format import format_stat_value
from stats.tests.factories import StatDefinitionFactory

pytestmark = pytest.mark.django_db

# Stats where a lower value is better. Flipping any of these would invert
# leaderboards and ranking components, so each is pinned by name.
LOWER_IS_BETTER = [
    "team.turnovers_lost",
    "team.fumbles_lost",
    "team.interceptions_thrown",
    "team.sacks_allowed",
    "team.penalties",
    "team.penalty_yards",
    "team.total_yards_allowed",
    "team.points_allowed_per_game",
    "team.def_ppa",
    "team.def_success_rate",
    "team.def_explosiveness",
    "team.off_havoc_total",
    "team.off_stuff_rate",
    "player.passing_interceptions",
    "player.fumbles",
    "player.fumbles_lost",
]

HIGHER_IS_BETTER = [
    "team.off_ppa",
    "team.off_success_rate",
    "team.def_havoc_total",
    "team.def_stuff_rate",
    "team.turnover_margin",
    "team.sacks",
    "player.passing_yards",
    "player.sacks",
]


def _snapshot() -> list[tuple[object, ...]]:
    """Return every row's full contents, including its primary key."""
    return list(StatDefinition.objects.order_by("pk").values_list())


def test_first_run_creates_every_definition() -> None:
    """An empty table gets one row per entry in the file."""
    specs = load_specs()
    result = seed_stat_definitions()
    assert (result.created, result.updated, result.unchanged) == (len(specs), 0, 0)
    assert StatDefinition.objects.count() == len(specs)
    assert result.written == len(specs)


def test_running_the_seed_twice_changes_nothing() -> None:
    """A second run writes no rows, so keys and contents stay identical."""
    seed_stat_definitions()
    before = _snapshot()

    result = seed_stat_definitions()

    assert (result.created, result.updated) == (0, 0)
    assert result.unchanged == len(load_specs())
    assert _snapshot() == before


def test_unchanged_run_issues_no_write_statements() -> None:
    """An unchanged run only reads, so it leaves no dead tuples behind."""
    seed_stat_definitions()
    with CaptureQueriesContext(connection) as queries:
        seed_stat_definitions()
    statements = [q["sql"].split()[0].upper() for q in queries.captured_queries]
    assert "INSERT" not in statements
    assert "UPDATE" not in statements


def test_changed_definition_is_updated_in_place() -> None:
    """Editing a seeded row is undone by the file, keeping its primary key."""
    seed_stat_definitions()
    row = StatDefinition.objects.get(key="team.off_ppa")
    StatDefinition.objects.filter(pk=row.pk).update(label="Edited", decimals=0)

    result = seed_stat_definitions()

    assert (result.created, result.updated) == (0, 1)
    fresh = StatDefinition.objects.get(key="team.off_ppa")
    assert fresh.pk == row.pk
    assert fresh.label == row.label
    assert fresh.decimals == row.decimals


def test_new_entry_is_added_and_existing_rows_are_untouched() -> None:
    """Adding an entry creates one row and leaves the others alone."""
    specs = load_specs()
    seed_stat_definitions(specs[:-1])
    before = _snapshot()

    result = seed_stat_definitions(specs)

    assert (result.created, result.updated) == (1, 0)
    assert _snapshot()[: len(before)] == before


def test_seed_never_deletes() -> None:
    """A row missing from the file, and deprecated flags set by it, are kept."""
    seed_stat_definitions()
    orphan = StatDefinitionFactory.create(key="team.retired_stat")

    seed_stat_definitions()
    seed_stat_definitions([replace(load_specs()[0], deprecated=True)])

    assert StatDefinition.objects.filter(pk=orphan.pk).exists()
    assert StatDefinition.objects.count() == len(load_specs()) + 1
    assert StatDefinition.objects.get(key=load_specs()[0].key).deprecated


def test_seed_reflects_every_column_of_the_file() -> None:
    """Each seeded row equals its entry, column by column."""
    seed_stat_definitions()
    for spec in load_specs():
        row = StatDefinition.objects.get(key=spec.key)
        for name, value in spec.model_fields().items():
            assert getattr(row, name) == value, (spec.key, name)


@pytest.mark.parametrize("key", LOWER_IS_BETTER)
def test_lower_is_better_polarity_is_pinned(key: str) -> None:
    """Stats where less is better are seeded with ``higher_is_better`` false."""
    seed_stat_definitions()
    assert StatDefinition.objects.get(key=key).higher_is_better is False


@pytest.mark.parametrize("key", HIGHER_IS_BETTER)
def test_higher_is_better_polarity_is_pinned(key: str) -> None:
    """Stats where more is better are seeded with ``higher_is_better`` true."""
    seed_stat_definitions()
    assert StatDefinition.objects.get(key=key).higher_is_better is True


def test_defensive_ppa_allowed_reads_the_defense_field() -> None:
    """Defensive PPA allowed maps to CFBD's ``defense.ppa`` and is lower-better."""
    seed_stat_definitions()
    row = StatDefinition.objects.get(key="team.def_ppa")
    assert (row.source_endpoint, row.source_field) == (
        "stats/season/advanced",
        "defense.ppa",
    )
    assert row.higher_is_better is False


def test_rate_stats_carry_a_sample_basis() -> None:
    """Every rate stat names what its sample is counted in."""
    seed_stat_definitions()
    rates = StatDefinition.objects.filter(is_rate=True)
    assert rates.exists()
    assert not rates.filter(sample_basis="none").exists()


def test_player_stats_without_positions_apply_to_all() -> None:
    """Passing is limited to quarterbacks; rushing applies to every position."""
    seed_stat_definitions()
    assert StatDefinition.objects.get(
        key="player.passing_yards"
    ).applicable_positions == ["QB"]
    assert (
        StatDefinition.objects.get(key="player.rushing_yards").applicable_positions
        == []
    )


def test_command_reports_counts() -> None:
    """The management command seeds and prints a summary."""
    out = StringIO()
    call_command("seed_stat_definitions", stdout=out)
    assert f"{len(load_specs())} created" in out.getvalue()
    out = StringIO()
    call_command("seed_stat_definitions", stdout=out)
    assert "0 created, 0 updated" in out.getvalue()


def test_seed_runs_as_a_startup_hook_before_the_admin_bootstrap() -> None:
    """The seed is registered in the base settings, ahead of the admin hook."""
    from config.settings import base

    hook = "stats.services.seed_stat_definitions.seed_stat_definitions"
    assert hook in base.STARTUP_HOOKS
    assert base.STARTUP_HOOKS.index(hook) < base.STARTUP_HOOKS.index(
        "accounts.services.bootstrap.bootstrap_admin"
    )


@pytest.mark.parametrize(
    "key", ["player.passing_completion_pct", "player.field_goal_pct"]
)
def test_cfbd_pct_stats_are_fractions_shown_as_percentages(key: str) -> None:
    """CFBD sends PCT as a 0 to 1 value, so it is a fraction and shows as 65.8%."""
    seed_stat_definitions()
    definition = StatDefinition.objects.get(key=key)
    assert definition.source_field.endswith("/PCT")
    assert definition.unit == StatUnit.FRACTION
    assert format_stat_value(definition, 0.658) == "65.8%"
