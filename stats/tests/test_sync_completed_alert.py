"""Tests for telling staff that a sync run finished (#716)."""

import httpx
import pytest
from django.urls import reverse

from accounts.models import (
    Notification,
    NotificationKind,
    NotificationPreference,
    WebhookDelivery,
    WebhookEvent,
)
from accounts.services import webhook_targets, webhooks
from accounts.tests.factories import UserFactory
from accounts.tests.factories.webhook import WebhookEndpointFactory
from core.models import SiteSetting
from core.services.runtime_settings import invalidate_cache
from stats.models import SyncRun
from stats.services import quota_monitor
from stats.services.cfbd_client import CfbdClient
from stats.services.sync_orchestrator import run_sync
from stats.services.sync_registry import (
    TEAMS,
    SyncContext,
    SyncRegistry,
    SyncResult,
)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _no_quota_snapshot(monkeypatch: pytest.MonkeyPatch) -> None:
    """Skip the post-sync quota snapshot, which would call the fake CFBD host."""
    monkeypatch.setattr(quota_monitor, "snapshot_after_sync", lambda client, run: None)


def _registry(*, fail: bool = False) -> SyncRegistry:
    """Register one teams sync that writes 7 rows, or raises when ``fail``."""
    reg = SyncRegistry()

    def sync(context: SyncContext) -> SyncResult:
        """Write rows, or fail on request."""
        if fail:
            raise RuntimeError("boom")
        return SyncResult(rows_upserted=7)

    reg.register(TEAMS, sync)
    return reg


def _run(*, scheduled: bool = False, fail: bool = False) -> SyncRun:
    """Run a sync with no real client."""

    def no_client(run_id: int) -> CfbdClient:
        """Return a client that is never called by the fake sync."""
        return CfbdClient(api_key="test-key-0123456789", base_url="https://cfbd.test")

    return run_sync(
        SyncRun.Kind.BACKFILL,
        2025,
        sync_registry=_registry(fail=fail),
        client_factory=no_client,
        scheduled=scheduled,
    )


def _accept(request: httpx.Request) -> httpx.Response:
    """Answer every webhook request with 204 so nothing leaves the process."""
    return httpx.Response(204)


def _completed() -> list[Notification]:
    """Return the completion notifications stored so far."""
    return list(Notification.objects.filter(kind=NotificationKind.SYNC_COMPLETED))


def test_a_finished_manual_run_tells_every_staff_member_once() -> None:
    """Staff get one message with counts and a link; other members get none."""
    staff = UserFactory.create(staff=True)
    other_staff = UserFactory.create(staff=True)
    UserFactory.create()
    run = _run()
    notes = _completed()
    assert {note.recipient for note in notes} == {staff, other_staff}
    note = notes[0]
    assert "2025" in note.title
    assert "7 rows" in note.body
    assert note.link == reverse("core:ops-sync-run", args=[run.pk])


def test_a_failed_run_sends_no_completion() -> None:
    """A failed run is covered by the failure alert only."""
    UserFactory.create(staff=True)
    _run(fail=True)
    assert _completed() == []
    assert Notification.objects.filter(kind=NotificationKind.SYNC_FAILED).exists()


def test_a_scheduled_run_is_quiet_by_default() -> None:
    """Weekly and status runs send nothing unless the setting is on."""
    UserFactory.create(staff=True)
    _run(scheduled=True)
    assert _completed() == []


def test_a_scheduled_run_notifies_when_the_setting_is_on() -> None:
    """Turning the setting on tells staff about scheduled runs too."""
    UserFactory.create(staff=True)
    SiteSetting.objects.create(key="NOTIFY_SYNC_SCHEDULED_COMPLETIONS", value="true")
    invalidate_cache()
    _run(scheduled=True)
    assert len(_completed()) == 1


def test_a_staff_member_can_turn_the_kind_off() -> None:
    """The preference suppresses the inbox entry for that member only."""
    quiet = UserFactory.create(staff=True)
    loud = UserFactory.create(staff=True)
    NotificationPreference.objects.create(
        user=quiet, kind=NotificationKind.SYNC_COMPLETED, enabled=False
    )
    _run()
    assert [note.recipient for note in _completed()] == [loud]


def test_a_subscribed_webhook_receives_the_completion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Staff kinds reach webhook endpoints subscribed to the same event."""
    monkeypatch.setattr(
        webhooks, "http_transport", lambda: httpx.MockTransport(_accept)
    )
    monkeypatch.setattr(
        webhook_targets, "resolve", lambda host, port: ["93.184.216.34"]
    )
    endpoint = WebhookEndpointFactory.create(events=[WebhookEvent.SYNC_COMPLETED])
    _run()
    delivery = WebhookDelivery.objects.get(endpoint=endpoint)
    assert delivery.event == WebhookEvent.SYNC_COMPLETED
