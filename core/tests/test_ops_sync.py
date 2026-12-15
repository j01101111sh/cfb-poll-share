"""Tests for the staff-only manual sync and backfill wizard pages."""

from collections.abc import Generator
from datetime import timedelta
from typing import Any

import pytest
from django.tasks import TaskResultStatus
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.models import WorkerHeartbeat
from core.services import runtime_settings
from core.tests.support.layout import squash
from core.tests.support.task_backends import make_db_task_result
from stats.models import SyncRun
from stats.services.sync_registry import registry
from stats.tests.factories import ApiCallLogFactory, SyncRunFactory

pytestmark = pytest.mark.django_db

PAGE = "/ops/sync/"
POSTS = [
    "/ops/sync/manual/",
    "/ops/sync/backfill/",
    "/ops/sync/cancel/",
]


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


@pytest.mark.parametrize("path", [PAGE, "/ops/sync/running/"])
def test_pages_are_invisible_to_anonymous_and_regular_users(
    client: Client, path: str
) -> None:
    """Anonymous visitors go to login; non-staff get 404 (no owner)."""
    response = client.get(path)
    assert response.status_code == 302
    assert response["Location"].startswith(reverse("accounts:login"))
    user = UserFactory.create()
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    assert client.get(path).status_code == 404


@pytest.mark.parametrize("path", POSTS)
def test_actions_are_invisible_to_non_staff(
    client: Client, path: str, enqueued_tasks: list[Any]
) -> None:
    """No one but staff can start, confirm or cancel anything."""
    data = {
        "season": "2025",
        "seasons": "2025",
        "resources": ["teams"],
        "confirm": "on",
    }
    anonymous = client.post(path, data)
    assert anonymous.status_code == 302
    assert anonymous["Location"].startswith(reverse("accounts:login"))
    user = UserFactory.create()
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    assert client.post(path, data).status_code == 404
    assert enqueued_tasks == []


@pytest.mark.usefixtures("recorded_manifest")
def test_staff_see_forms_and_idle_progress(client: Client) -> None:
    """The page offers both forms and says nothing is running."""
    html = squash(_staff(client).get(PAGE).content.decode())
    assert "Sync now" in html
    assert "Backfill wizard" in html
    assert "No sync is running." in html
    assert 'hx-get="/ops/sync/running/"' in html


@pytest.mark.usefixtures("recorded_manifest")
def test_running_panel_shows_progress_and_cancel(client: Client) -> None:
    """A running sync shows resources finished and a cancel button; htmx gets only the panel."""
    SyncRunFactory.create(
        status=SyncRun.Status.RUNNING, completed_resources=["teams"], calls_used=2
    )
    response = _staff(client).get(
        "/ops/sync/running/", **{"HTTP_HX_REQUEST_TYPE": "partial"}
    )
    html = squash(response.content.decode())
    assert html.startswith('<section id="running"')
    assert f"1 of {len(registry.names())}" in html
    assert "Cancel running sync" in html


@pytest.mark.usefixtures("recorded_manifest")
def test_running_panel_counts_logged_calls_against_an_estimate(client: Client) -> None:
    """The panel shows calls made so far of the expected total, not the saved 0 (#728)."""
    run = SyncRunFactory.create(status=SyncRun.Status.RUNNING, calls_used=0)
    ApiCallLogFactory.create_batch(3, sync_run=run)
    html = squash(
        _staff(client)
        .get("/ops/sync/running/", **{"HTTP_HX_REQUEST_TYPE": "partial"})
        .content.decode()
    )
    assert "3 of about" in html


@pytest.mark.usefixtures("recorded_manifest")
def test_manual_sync_shows_the_estimate_before_starting(
    client: Client, enqueued_tasks: list[Any]
) -> None:
    """The first step prices the sync and starts nothing."""
    response = _staff(client).post("/ops/sync/manual/", {"season": "2025", "week": "3"})
    html = squash(response.content.decode())
    assert response.status_code == 200
    assert "Sync season 2025 week 3" in html
    assert f">{registry.season_calls() + 1}<" in html
    assert "Confirm and start" in html
    assert enqueued_tasks == []


def test_manual_sync_starts_on_confirmation(
    client: Client, enqueued_tasks: list[Any]
) -> None:
    """Confirming enqueues the sync and returns to the page."""
    response = _staff(client).post(
        "/ops/sync/manual/", {"season": "2025", "week": "", "confirm": "on"}
    )
    assert response.status_code == 302
    assert response["Location"] == "/ops/sync/?notice=manual"
    assert enqueued_tasks[0].kwargs == {"season": 2025, "week": None}


@pytest.mark.usefixtures("recorded_manifest")
@pytest.mark.parametrize("data", [{"season": "1850"}, {"season": "2025", "week": "99"}])
def test_manual_sync_rejects_bad_input(
    client: Client, data: dict[str, str], enqueued_tasks: list[Any]
) -> None:
    """Out-of-range seasons and weeks re-show the form with an error."""
    response = _staff(client).post("/ops/sync/manual/", data)
    assert response.status_code == 400
    assert 'role="alert"' in response.content.decode()
    assert enqueued_tasks == []


def test_manual_sync_refuses_while_another_runs(
    client: Client, enqueued_tasks: list[Any]
) -> None:
    """A confirmed start while a run is going is turned away, not queued."""
    SyncRunFactory.create(status=SyncRun.Status.RUNNING)
    response = _staff(client).post(
        "/ops/sync/manual/", {"season": "2025", "confirm": "on"}
    )
    assert response["Location"] == "/ops/sync/?notice=busy"
    assert enqueued_tasks == []


@pytest.mark.usefixtures("recorded_manifest")
def test_backfill_plan_needs_confirmation(
    client: Client, enqueued_tasks: list[Any]
) -> None:
    """The plan lists seasons and the quota, and nothing starts until confirmed."""
    names = registry.names()
    response = _staff(client).post(
        "/ops/sync/backfill/", {"seasons": "2023-2024", "resources": names}
    )
    html = squash(response.content.decode())
    assert response.status_code == 200
    assert "Backfill 2024, 2023" in html
    assert "can be spent before the reserve" in html
    assert enqueued_tasks == []


def test_backfill_starts_on_confirmation(
    client: Client, enqueued_tasks: list[Any]
) -> None:
    """Confirming enqueues the seasons newest first with the chosen resources."""
    names = registry.names()
    response = _staff(client).post(
        "/ops/sync/backfill/",
        {"seasons": "2023-2024", "resources": names, "confirm": "on"},
    )
    assert response["Location"] == "/ops/sync/?notice=backfill"
    assert enqueued_tasks[0].kwargs == {"seasons": [2024, 2023], "resources": names}


@pytest.mark.usefixtures("recorded_manifest")
def test_backfill_that_breaks_the_reserve_cannot_be_confirmed(
    client: Client, enqueued_tasks: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An oversize plan shows no confirm button, and a forged confirm starts nothing."""
    monkeypatch.setenv("CFBD_MONTHLY_LIMIT", "5")
    runtime_settings.invalidate_cache()
    data = {"seasons": "2020-2024", "resources": registry.names()}
    staff = _staff(client)
    html = squash(staff.post("/ops/sync/backfill/", data).content.decode())
    assert "Pick fewer seasons" in html
    assert "Confirm and start" not in html
    forged = staff.post("/ops/sync/backfill/", data | {"confirm": "on"})
    assert forged["Location"] == "/ops/sync/"
    assert enqueued_tasks == []
    runtime_settings.invalidate_cache()


@pytest.mark.usefixtures("recorded_manifest")
def test_backfill_rejects_bad_seasons(client: Client) -> None:
    """A bad season spec shows its error."""
    response = _staff(client).post(
        "/ops/sync/backfill/",
        {"seasons": "1999", "resources": registry.names()},
    )
    assert response.status_code == 400
    assert "outside" in response.content.decode()


def test_cancel_flags_running_syncs(client: Client) -> None:
    """Cancel marks running runs and reports it; with none running it says so."""
    staff = _staff(client)
    assert staff.post("/ops/sync/cancel/")["Location"] == "/ops/sync/?notice=idle"
    run = SyncRunFactory.create(status=SyncRun.Status.RUNNING)
    assert staff.post("/ops/sync/cancel/")["Location"] == "/ops/sync/?notice=cancelled"
    run.refresh_from_db()
    assert run.cancel_requested


def _panel(client: Client) -> str:
    """Return the running panel as htmx would fetch it."""
    response = _staff(client).get(
        "/ops/sync/running/", **{"HTTP_HX_REQUEST_TYPE": "partial"}
    )
    return squash(response.content.decode())


@pytest.mark.usefixtures("recorded_manifest")
@pytest.mark.parametrize("finished", [0, 3, "all"])
def test_progress_bar_at_zero_partial_and_complete(
    client: Client, finished: int | str
) -> None:
    """The bar is an accessible progressbar whose values follow the run."""
    names = registry.names()
    done = names if finished == "all" else names[: int(finished)]
    SyncRunFactory.create(
        status=SyncRun.Status.RUNNING,
        kind=SyncRun.Kind.BACKFILL,
        completed_resources=done,
    )
    html = _panel(client)
    assert 'role="progressbar"' in html
    assert 'aria-valuemin="0"' in html
    assert f'aria-valuenow="{len(done)}"' in html
    assert f'aria-valuemax="{len(names)}"' in html
    assert f"{len(done)} of {len(names)}" in html
    assert "style=" not in html
    assert "<script" not in html


@pytest.mark.usefixtures("recorded_manifest")
def test_running_panel_lists_each_resource_with_its_state(client: Client) -> None:
    """Finished resources say done, the next says running, the rest waiting."""
    names = registry.names()
    SyncRunFactory.create(
        status=SyncRun.Status.RUNNING,
        kind=SyncRun.Kind.BACKFILL,
        completed_resources=names[:1],
    )
    html = _panel(client)
    assert f"{names[0]}<span" in html
    assert html.count("done") >= 1
    assert html.count("running") >= 1
    assert html.count("waiting") == len(names) - 2


@pytest.mark.usefixtures("recorded_manifest")
def test_backfill_form_starts_with_nothing_ticked_and_offers_check_buttons(
    client: Client,
) -> None:
    """No resource is ticked on load, and the check all/none buttons are present."""
    html = _staff(client).get(PAGE).content.decode()
    form = html.split('action="/ops/sync/backfill/"', 1)[1].split("</form>", 1)[0]
    assert 'name="resources"' in form
    assert "checked" not in form
    assert 'data-check-all="resources"' in form
    assert 'data-check-none="resources"' in form


@pytest.mark.usefixtures("recorded_manifest")
def test_backfill_with_nothing_ticked_is_rejected(client: Client) -> None:
    """Submitting with no resource ticked asks for a pick instead of starting."""
    response = _staff(client).post("/ops/sync/backfill/", {"seasons": "2024"})
    assert response.status_code == 400
    assert "required" in response.content.decode()


@pytest.mark.usefixtures("recorded_manifest")
def test_start_is_refused_without_a_key_or_worker(
    client: Client, monkeypatch: pytest.MonkeyPatch, enqueued_tasks: list[Any]
) -> None:
    """With no key and no worker heartbeat nothing is queued and the page says why."""
    monkeypatch.delenv("CFBD_API_KEY")
    runtime_settings.invalidate_cache()
    WorkerHeartbeat.objects.all().delete()
    staff = _staff(client)
    backfill = {"seasons": "2024", "resources": registry.names(), "confirm": "on"}
    for path, data in (
        ("/ops/sync/manual/", {"season": "2025", "confirm": "on"}),
        ("/ops/sync/backfill/", backfill),
    ):
        response = staff.post(path, data)
        html = squash(response.content.decode())
        assert response.status_code == 200
        assert "Syncs cannot start yet" in html
        assert "No CFBD API key is set" in html
        assert "No task worker has reported in yet" in html
    assert enqueued_tasks == []
    review = staff.post("/ops/sync/manual/", {"season": "2025"})
    assert review.status_code == 200
    assert "Syncs cannot start yet" in squash(review.content.decode())
    assert "Syncs cannot start yet" in staff.get(PAGE).content.decode()


@pytest.mark.usefixtures("recorded_manifest")
def test_start_is_refused_when_the_worker_went_quiet(
    client: Client, enqueued_tasks: list[Any]
) -> None:
    """A stale heartbeat blocks starting, naming how long ago the worker reported."""
    WorkerHeartbeat.objects.update(last_run_at=timezone.now() - timedelta(hours=1))
    response = _staff(client).post(
        "/ops/sync/manual/", {"season": "2025", "confirm": "on"}
    )
    assert response.status_code == 200
    assert "looks stopped" in squash(response.content.decode())
    assert enqueued_tasks == []


@pytest.mark.usefixtures("recorded_manifest")
def test_page_has_no_warning_when_ready(client: Client) -> None:
    """With a key and a fresh heartbeat the warning is absent."""
    assert "Syncs cannot start yet" not in _staff(client).get(PAGE).content.decode()


def _queue(task_path: str, **kwargs: object) -> None:
    """Insert a waiting django-tasks-db row for ``task_path`` with ``kwargs``."""
    row = make_db_task_result(status=TaskResultStatus.READY, task_path=task_path)
    row.args_kwargs = {"args": [], "kwargs": kwargs}
    row.save()


@pytest.mark.usefixtures("recorded_manifest")
def test_queued_jobs_show_in_the_running_panel(client: Client) -> None:
    """Jobs no worker has started appear in order, and other tasks are ignored."""
    _queue("stats.tasks.manual_sync.run_manual_sync", season=2025, week=3)
    _queue("stats.tasks.backfill.run_backfill", seasons=[2023, 2024], resources=None)
    _queue("stats.tasks.snapshot_quota.snapshot_quota")
    make_db_task_result(
        status=TaskResultStatus.RUNNING,
        started_at=timezone.now(),
        task_path="stats.tasks.manual_sync.run_manual_sync",
    )
    html = squash(_staff(client).get("/ops/sync/").content.decode())
    assert "Waiting for a worker (2)" in html
    assert "Sync season 2025 week 3" in html
    assert html.index("Sync season 2025") < html.index("Backfill 2023, 2024")
    assert "may not start" not in html


@pytest.mark.usefixtures("recorded_manifest")
def test_no_queued_section_when_nothing_waits(client: Client) -> None:
    """The waiting list is absent when the queue is empty."""
    html = squash(_staff(client).get("/ops/sync/").content.decode())
    assert "Waiting for a worker" not in html


@pytest.mark.usefixtures("recorded_manifest")
def test_stale_worker_warns_about_queued_jobs(client: Client) -> None:
    """A queue with no recent heartbeat warns that jobs may not start."""
    WorkerHeartbeat.objects.all().delete()
    _queue("stats.tasks.restart_sync.restart_sync", run_id=7)
    html = squash(_staff(client).get("/ops/sync/running/").content.decode())
    assert "Restart run 7" in html
    assert "may not start" in html


@pytest.mark.usefixtures("recorded_manifest")
def test_confirm_page_notes_jobs_already_waiting(client: Client) -> None:
    """The confirm step warns when other sync jobs are already queued."""
    _queue("stats.tasks.manual_sync.run_manual_sync", season=2025, week=None)
    response = _staff(client).post("/ops/sync/manual/", {"season": "2025"})
    assert "1 sync job already waiting" in squash(response.content.decode())
