"""Tests that stats can be re-derived from the archive with zero CFBD calls."""

import json
from collections.abc import Callable

import httpx
import pytest

from core.tests.support.cfbd_fixtures import JSONValue
from stats.models import (
    ApiCallLog,
    Conference,
    QuotaSnapshot,
    SyncRun,
    Team,
    TeamSeason,
)
from stats.services import quota_monitor
from stats.services import sync_teams as teams_module
from stats.services.cfbd_client import CfbdClient
from stats.services.rederive import rederive
from stats.services.sync_orchestrator import run_sync
from stats.services.sync_registry import TEAMS

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def logo_downloads(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace logo downloads (network) with a no-op."""
    monkeypatch.setattr(teams_module, "download_logo", lambda team, url: None)


def _live_client(
    cfbd_fixture: Callable[[str], JSONValue],
) -> Callable[[int], CfbdClient]:
    """Return a client factory serving the recorded teams fixtures over a mock transport."""
    bodies = {
        "/conferences": cfbd_fixture("conferences_example"),
        "/teams": cfbd_fixture("teams_example"),
    }

    def handler(request: httpx.Request) -> httpx.Response:
        """Answer each endpoint from its fixture."""
        return httpx.Response(
            200, content=json.dumps(bodies[request.url.path]).encode()
        )

    def factory(run_id: int) -> CfbdClient:
        """Build a client stamped with ``run_id``."""
        return CfbdClient(
            api_key="test-key-0123456789",
            base_url="https://cfbd.test",
            transport=httpx.MockTransport(handler),
            sync_run_id=run_id,
            sleep=lambda _: None,
        )

    return factory


def test_teams_are_rebuilt_from_the_archive_with_zero_calls(
    cfbd_fixture: Callable[[str], JSONValue],
) -> None:
    """After the stored rows are wiped, re-deriving restores them and calls nothing."""
    live = run_sync(
        SyncRun.Kind.FULL,
        2025,
        resources=[TEAMS],
        client_factory=_live_client(cfbd_fixture),
    )
    assert live.status == SyncRun.Status.SUCCEEDED
    teams = Team.objects.count()
    assert teams > 0
    calls = ApiCallLog.objects.count()
    snapshots = QuotaSnapshot.objects.count()

    TeamSeason.objects.all().delete()
    Team.objects.all().delete()
    Conference.objects.all().delete()

    run = rederive(2025, resources=[TEAMS])

    assert run.status == SyncRun.Status.SUCCEEDED, run.error
    assert run.kind == SyncRun.Kind.REDERIVE
    assert run.calls_used == 0
    assert Team.objects.count() == teams
    assert TeamSeason.objects.filter(season_id=2025).exists()
    assert ApiCallLog.objects.count() == calls
    assert QuotaSnapshot.objects.count() == snapshots


def test_rederive_skips_the_budget_guard(
    monkeypatch: pytest.MonkeyPatch,
    cfbd_fixture: Callable[[str], JSONValue],
) -> None:
    """A paused budget does not stop a run that makes no calls."""
    run_sync(
        SyncRun.Kind.FULL,
        2025,
        resources=[TEAMS],
        client_factory=_live_client(cfbd_fixture),
    )

    def paused(*, essential: bool) -> None:
        """Fail like a spent budget."""
        raise AssertionError("budget guard must not run")

    monkeypatch.setattr(quota_monitor, "ensure_budget", paused)
    run = rederive(2025, resources=[TEAMS])
    assert run.status == SyncRun.Status.SUCCEEDED


def test_rederive_fails_the_resource_when_nothing_was_archived() -> None:
    """A season that was never fetched fails the run instead of silently doing nothing."""
    run = rederive(1999, resources=[TEAMS])
    assert run.status == SyncRun.Status.FAILED
    assert run.failed_resource == TEAMS
    assert "ArchiveMissError" in run.error
