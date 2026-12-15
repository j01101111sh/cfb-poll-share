"""Tests for the live call count and expected total of a sync run."""

import pytest

from stats.models import SyncRun
from stats.services import backfill
from stats.services.run_progress import run_progress
from stats.services.sync_registry import SyncContext, SyncRegistry, SyncResult
from stats.tests.factories import ApiCallLogFactory, SyncRunFactory

pytestmark = pytest.mark.django_db


def _ok(context: SyncContext) -> SyncResult:
    """Succeed without doing anything."""
    return SyncResult()


def _registry() -> SyncRegistry:
    """Return a registry whose resources cost 10 and 30 calls a season."""
    reg = SyncRegistry()
    reg.register("teams", _ok, season_calls=10)
    reg.register("games", _ok, depends_on=["teams"], season_calls=30)
    return reg


def test_running_run_counts_logged_calls_before_any_resource_finishes() -> None:
    """Regression for #728: calls show while the first resource is still going."""
    run = SyncRunFactory.create(status=SyncRun.Status.RUNNING, calls_used=0)
    ApiCallLogFactory.create_batch(3, sync_run=run)
    progress = run_progress(run, _registry())
    assert progress.calls_made == 3
    assert progress.calls_expected == 40 + backfill.SNAPSHOT_CALLS


def test_expected_total_never_falls_below_calls_made() -> None:
    """An under-estimate does not show fewer expected calls than were made."""
    run = SyncRunFactory.create(status=SyncRun.Status.RUNNING)
    ApiCallLogFactory.create_batch(60, sync_run=run)
    assert run_progress(run, _registry()).calls_expected == 60


def test_expected_total_follows_the_requested_resources() -> None:
    """A partial run is priced only for the resources it asked for."""
    run = SyncRunFactory.create(
        status=SyncRun.Status.RUNNING, requested_resources=["teams"]
    )
    progress = run_progress(run, _registry())
    assert progress.calls_expected == 10 + backfill.SNAPSHOT_CALLS


def test_finished_run_shows_saved_count_and_no_estimate() -> None:
    """A finished run reports its saved count and drops the estimate."""
    run = SyncRunFactory.create(status=SyncRun.Status.SUCCEEDED, calls_used=7)
    progress = run_progress(run, _registry())
    assert progress.calls_made == 7
    assert progress.calls_expected is None


def test_unknown_requested_resource_falls_back_to_the_count() -> None:
    """A resource no longer registered leaves the count without a total."""
    run = SyncRunFactory.create(
        status=SyncRun.Status.RUNNING, requested_resources=["gone"]
    )
    ApiCallLogFactory.create(sync_run=run)
    progress = run_progress(run, _registry())
    assert progress.calls_made == 1
    assert progress.calls_expected is None
