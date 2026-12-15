"""Tests for the staff-only restart of a failed sync (#718)."""

from collections.abc import Generator
from typing import Any

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.models import WorkerHeartbeat
from core.services import runtime_settings
from core.tests.support.layout import squash
from stats.models import SyncRun
from stats.tests.factories import SyncRunFactory

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]


@pytest.fixture(autouse=True)
def ready_to_sync(monkeypatch: pytest.MonkeyPatch) -> Generator[None]:
    """Give every test a CFBD key and a live worker, so starts are allowed."""
    monkeypatch.setenv("CFBD_API_KEY", "test-key")
    runtime_settings.invalidate_cache()
    WorkerHeartbeat.objects.create(worker_id="w1", last_run_at=timezone.now())
    yield
    runtime_settings.invalidate_cache()


def _staff(client: Client) -> Client:
    """Sign ``client`` in as staff and return it."""
    user = UserFactory.create(staff=True)
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def _failed_run() -> SyncRun:
    """Create a failed run that has finished the teams resource."""
    return SyncRunFactory.create(
        status=SyncRun.Status.FAILED,
        season=2025,
        completed_resources=["teams"],
        failed_resource="games",
        error="boom",
        failed_units={"game_stats": {"regular:3": "HTTP 400"}},
    )


def test_restart_is_invisible_to_anonymous_and_non_staff(
    client: Client, enqueued_tasks: list[Any]
) -> None:
    """Only staff reach the restart; no owner exists for a sync run."""
    run = _failed_run()
    url = reverse("core:ops-sync-restart", args=[run.pk])
    anonymous = client.post(url, {"confirm": "on"})
    assert anonymous.status_code == 302
    assert anonymous["Location"].startswith(reverse("accounts:login"))
    user = UserFactory.create()
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    assert client.post(url, {"confirm": "on"}).status_code == 404
    assert enqueued_tasks == []


def test_run_page_offers_restart_only_for_a_restartable_run(client: Client) -> None:
    """The button and the failed units show on a failed run, not a succeeded one."""
    staff = _staff(client)
    run = _failed_run()
    html = squash(
        staff.get(reverse("core:ops-sync-run", args=[run.pk])).content.decode()
    )
    assert "Restart this sync" in html
    assert "regular:3: HTTP 400" in html
    done = SyncRunFactory.create(status=SyncRun.Status.SUCCEEDED, season=2024)
    page = staff.get(reverse("core:ops-sync-run", args=[done.pk]))
    assert "Restart this sync" not in page.content.decode()


def test_restart_shows_the_remaining_calls_then_enqueues_on_confirm(
    client: Client, enqueued_tasks: list[Any]
) -> None:
    """Step one prices only the unfinished resources; step two queues the resume."""
    staff = _staff(client)
    run = _failed_run()
    url = reverse("core:ops-sync-restart", args=[run.pk])
    review = staff.post(url)
    html = squash(review.content.decode())
    assert review.status_code == 200
    assert "Confirm and start" in html
    assert '<th scope="row" class="py-1 text-left font-normal"> teams' not in html
    assert enqueued_tasks == []
    confirmed = staff.post(url, {"confirm": "on"})
    assert confirmed.status_code == 302
    assert confirmed["Location"] == "/ops/sync/?notice=restart"
    assert enqueued_tasks[0].kwargs == {"run_id": run.pk}


def test_restart_of_a_superseded_run_goes_back_to_the_run(
    client: Client, enqueued_tasks: list[Any]
) -> None:
    """A run a later run replaced cannot be restarted."""
    old = _failed_run()
    SyncRunFactory.create(status=SyncRun.Status.SUCCEEDED, season=2025)
    response = _staff(client).post(
        reverse("core:ops-sync-restart", args=[old.pk]), {"confirm": "on"}
    )
    assert response.status_code == 302
    assert response["Location"] == reverse("core:ops-sync-run", args=[old.pk])
    assert enqueued_tasks == []


def test_restart_is_refused_while_another_sync_runs(
    client: Client, enqueued_tasks: list[Any]
) -> None:
    """A running sync sends staff back with the busy notice."""
    run = _failed_run()
    SyncRunFactory.create(status=SyncRun.Status.RUNNING, season=2020)
    response = _staff(client).post(
        reverse("core:ops-sync-restart", args=[run.pk]), {"confirm": "on"}
    )
    assert response["Location"] == "/ops/sync/?notice=busy"
    assert enqueued_tasks == []


def test_restart_is_refused_without_a_worker(
    client: Client, enqueued_tasks: list[Any]
) -> None:
    """With no worker heartbeat the restart is not queued and the page says why."""
    WorkerHeartbeat.objects.all().delete()
    run = _failed_run()
    response = _staff(client).post(
        reverse("core:ops-sync-restart", args=[run.pk]), {"confirm": "on"}
    )
    assert response.status_code == 200
    assert "Syncs cannot start yet" in squash(response.content.decode())
    assert enqueued_tasks == []
