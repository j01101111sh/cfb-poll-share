"""Tests for the staff-only operations dashboard and its swappable panels."""

from datetime import UTC, datetime, timedelta

import pytest
from django.contrib.auth.models import AnonymousUser
from django.test import Client
from django.urls import reverse

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.services.ops_dashboard import (
    PANELS,
    build_worker_panel,
    can_view_ops_dashboard,
)
from core.tests.factories import ScheduleStateFactory, WorkerHeartbeatFactory
from core.tests.support.layout import squash
from predictions.tests.factories import LockSweepRunFactory, MissedLockFactory
from stats.models import SyncRun
from stats.tests.factories import (
    DataQualityFindingFactory,
    QuotaSnapshotFactory,
    SyncRunFactory,
)

pytestmark = pytest.mark.django_db

URL = "/ops/"
PARTIAL = {"headers": {"HX-Request-Type": "partial"}}
NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


def _staff_client(client: Client, **traits: bool) -> Client:
    """Sign ``client`` in as a staff user and return it."""
    user = UserFactory.create(**({"staff": True} | traits))
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


@pytest.mark.parametrize("path", [URL, "/ops/panels/quota/"])
def test_anonymous_is_sent_to_sign_in(client: Client, path: str) -> None:
    """Anonymous visitors are redirected to login and return afterwards."""
    response = client.get(path)
    assert response.status_code == 302
    assert response["Location"] == f"{reverse('accounts:login')}?next={path}"


def test_anonymous_htmx_panel_request_redirects_the_whole_window(
    client: Client,
) -> None:
    """An expired session mid-page sends the browser to login, not into a panel."""
    path = "/ops/panels/quota/"
    response = client.get(
        path, headers={"HX-Request": "true", "HX-Request-Type": "partial"}
    )
    assert response.status_code == 204
    assert response["HX-Redirect"] == f"{reverse('accounts:login')}?next={path}"


@pytest.mark.parametrize("path", [URL, "/ops/panels/quota/"])
def test_regular_user_gets_404(client: Client, path: str) -> None:
    """A signed-in user without staff rights gets a 404.

    The page has no owner, so "owner" and "other user" are the same case.
    """
    user = UserFactory.create()
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    assert client.get(path).status_code == 404


def test_inactive_staff_and_anonymous_are_refused_by_the_access_rule() -> None:
    """An inactive staff account, like an anonymous visitor, may not view."""
    user = UserFactory.create(staff=True, is_active=False)
    assert can_view_ops_dashboard(user) is False
    assert can_view_ops_dashboard(AnonymousUser()) is False
    assert can_view_ops_dashboard(UserFactory.create(staff=True)) is True


@pytest.mark.usefixtures("recorded_manifest")
@pytest.mark.parametrize("traits", [{"staff": True}, {"superuser": True}])
def test_staff_see_every_panel(client: Client, traits: dict[str, bool]) -> None:
    """Staff and superusers get every panel, with empty-state text on a fresh install."""
    client = _staff_client(client, **traits)
    response = client.get(URL)
    assert response.status_code == 200
    html = squash(response.content.decode())
    for panel in PANELS:
        assert f'id="{panel}"' in html
    assert "No sync runs yet" in html
    assert "No worker heartbeat yet" in html
    assert "No snapshot yet" in html
    assert "No checks have run yet" in html
    assert "No lock sweep has finished yet" in html
    assert 'hx-get="/ops/panels/quota/"' in html


@pytest.mark.usefixtures("recorded_manifest")
def test_panels_show_recorded_data(client: Client) -> None:
    """Quota, runs, heartbeat and schedule rows from the database appear."""
    QuotaSnapshotFactory.create(used=420, taken_at=datetime.now(UTC))
    SyncRunFactory.create(
        status=SyncRun.Status.FAILED, calls_used=37, rows_upserted=1234
    )
    WorkerHeartbeatFactory.create(last_run_at=datetime.now(UTC))
    ScheduleStateFactory.create(name="stats.snapshot_quota")
    client = _staff_client(client)
    html = squash(client.get(URL).content.decode())
    assert "420" in html
    assert "Failed" in html
    assert "1234" in html
    assert "Worker is up" in html
    assert "stats.snapshot_quota" in html


@pytest.mark.usefixtures("recorded_manifest")
@pytest.mark.parametrize("panel", ["quota", "runs", "quality", "worker", "locks"])
def test_partial_request_returns_only_that_panel(client: Client, panel: str) -> None:
    """An htmx swap gets the one section, not the page, and the cache is told to vary."""
    client = _staff_client(client)
    response = client.get(
        f"/ops/panels/{panel}/", **{"HTTP_HX_REQUEST_TYPE": "partial"}
    )
    assert response.status_code == 200
    html = squash(response.content.decode())
    assert html.startswith(f'<section id="{panel}"')
    assert "<html" not in html
    assert "HX-Request-Type" in response["Vary"]
    for other in set(PANELS) - {panel}:
        assert f'id="{other}"' not in html


@pytest.mark.usefixtures("recorded_manifest")
def test_panel_url_without_htmx_renders_the_page(client: Client) -> None:
    """History restore and no-JS visits get the whole dashboard."""
    client = _staff_client(client)
    response = client.get("/ops/panels/runs/", **{"HTTP_HX_REQUEST_TYPE": "full"})
    html = squash(response.content.decode())
    assert html.startswith("<!DOCTYPE html>")
    assert 'id="quota"' in html
    assert "HX-Request-Type" in response["Vary"]


def test_unknown_panel_is_404(client: Client) -> None:
    """A panel slug that does not exist is a 404, even for staff."""
    client = _staff_client(client)
    assert client.get("/ops/panels/nope/").status_code == 404


def test_worker_panel_age_and_liveness() -> None:
    """The heartbeat's age decides whether the worker counts as up."""
    WorkerHeartbeatFactory.create(last_run_at=NOW - timedelta(seconds=45))
    fresh = build_worker_panel(NOW)
    assert fresh.age_seconds == 45
    assert fresh.alive
    stale = build_worker_panel(NOW + timedelta(hours=1))
    assert not stale.alive


def test_worker_panel_without_heartbeat() -> None:
    """No heartbeat means no age and not alive."""
    panel = build_worker_panel(NOW)
    assert panel.age_seconds is None
    assert not panel.alive


@pytest.mark.usefixtures("recorded_manifest")
def test_quality_panel_lists_findings(client: Client) -> None:
    """Findings and per-check counts of the latest checked run appear."""
    run = SyncRunFactory.create(
        quality_checked_at=NOW,
        quality_summary={"completed_without_score": 1, "duplicate_game": 0},
    )
    DataQualityFindingFactory.create(sync_run=run, subject="Game 4242")
    client = _staff_client(client)
    html = squash(client.get(URL).content.decode())
    assert "1 issue found" in html
    assert "Game 4242" in html
    assert "Completed without score" in html


@pytest.mark.usefixtures("recorded_manifest")
def test_locks_panel_shows_sweep_and_missed_locks(client: Client) -> None:
    """The panel shows the last sweep, the warning state and missed locks."""
    client = _staff_client(client)
    LockSweepRunFactory.create(finished_at=datetime.now(UTC), picks=3)
    MissedLockFactory.create(deadline=datetime.now(UTC) - timedelta(days=1))
    html = squash(
        client.get("/ops/panels/locks/", headers=PARTIAL["headers"]).content.decode()
    )
    assert "3 picks" in html
    assert "1 missed lock this week" in html
    assert 'hx-get="/ops/panels/locks/"' in html


def test_locks_panel_links_a_missed_game_to_its_page(client: Client) -> None:
    """A missed lock links to the game, also one with no kickoff time."""
    client = _staff_client(client)
    missed = MissedLockFactory.create(
        deadline=datetime.now(UTC) - timedelta(days=1),
        game__start_date=None,
        game__start_time_tbd=True,
    )
    html = client.get("/ops/panels/locks/", headers=PARTIAL["headers"]).content.decode()
    assert f'href="{reverse("stats:game-page", args=[missed.game_id])}"' in html
