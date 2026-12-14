"""Tests for the data coverage grid on the sync page."""

import pytest
from django.test import Client

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.services.ops_coverage import CellState, coverage_grid
from core.tests.support.layout import squash
from stats.models import SyncRun
from stats.services.season import current_season
from stats.services.sync_registry import registry
from stats.tests.factories import SyncRunFactory

pytestmark = pytest.mark.django_db


def _cells(season: int) -> dict[str, CellState]:
    """Return each resource's state for ``season``."""
    grid = coverage_grid()
    index = grid.seasons.index(season)
    return {row.resource: row.cells[index] for row in grid.rows}


def test_empty_database_shows_current_season_not_started() -> None:
    """With no runs the grid has the current season, all not started."""
    grid = coverage_grid()
    assert grid.seasons == (current_season(),)
    assert [row.resource for row in grid.rows] == registry.names()
    assert {row.cells[0] for row in grid.rows} == {CellState.NOT_STARTED}


def test_completed_resources_are_complete_even_if_the_run_failed() -> None:
    """What a failed run finished counts; the rest stays not started."""
    first, *rest = registry.names()
    SyncRunFactory.create(
        season=2020, status=SyncRun.Status.FAILED, completed_resources=[first]
    )
    cells = _cells(2020)
    assert cells[first] is CellState.COMPLETE
    assert {cells[name] for name in rest} == {CellState.NOT_STARTED}


def test_running_run_marks_its_next_resource_in_progress() -> None:
    """The first unfinished resource of a running run is in progress."""
    first, second, *rest = registry.names()
    SyncRunFactory.create(
        season=2021, status=SyncRun.Status.RUNNING, completed_resources=[first]
    )
    cells = _cells(2021)
    assert cells[first] is CellState.COMPLETE
    assert cells[second] is CellState.RUNNING
    assert {cells[name] for name in rest} == {CellState.NOT_STARTED}


def test_status_and_week_runs_do_not_count() -> None:
    """Game status runs and one-week re-syncs do not make a season complete."""
    names = registry.names()
    SyncRunFactory.create(
        season=2022, kind=SyncRun.Kind.STATUS, completed_resources=names
    )
    SyncRunFactory.create(season=2022, week=3, completed_resources=names)
    # A whole-season run that finished nothing puts the season in the grid.
    SyncRunFactory.create(season=2022, completed_resources=[])
    assert {*_cells(2022).values()} == {CellState.NOT_STARTED}


def test_seasons_are_listed_oldest_first() -> None:
    """Every season with a run appears once, oldest first."""
    SyncRunFactory.create(season=2024)
    SyncRunFactory.create(season=2022)
    SyncRunFactory.create(season=2024)
    assert coverage_grid().seasons[:2] == (2022, 2024)


@pytest.mark.usefixtures("recorded_manifest")
def test_page_shows_the_grid_with_text_alternatives(client: Client) -> None:
    """Staff see the grid with accessible state labels."""
    SyncRunFactory.create(season=2023, completed_resources=registry.names())
    user = UserFactory.create(staff=True)
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    html = squash(client.get("/ops/sync/").content.decode())
    assert "Data in the database" in html
    assert ">2023<" in html
    assert "Complete" in html
    assert "Not started" in html
