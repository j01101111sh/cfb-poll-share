"""Tests for the Saturday lock and Sunday grading webhook recaps."""

import json
from datetime import timedelta

import httpx
import pytest
from django.utils import timezone

from accounts.models import WebhookDelivery
from accounts.services import webhook_targets, webhooks
from accounts.tests.factories import WebhookEndpointFactory
from predictions.models import Pick
from predictions.services.webhook_recaps import grading_recap, lock_recap
from predictions.tasks.webhook_recaps import send_grading_recap, send_lock_recap
from predictions.tests.factories import (
    GradeResultFactory,
    MissedLockFactory,
    PickFactory,
    PredictiveModelFactory,
)
from rankings.models import Visibility
from stats.tests.factories import GameFactory

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    """Create an endpoint that takes everything and answer every send with 204."""
    monkeypatch.setattr(
        webhook_targets, "resolve", lambda host, port: ["93.184.216.34"]
    )
    monkeypatch.setattr(
        webhooks,
        "http_transport",
        lambda: httpx.MockTransport(lambda request: httpx.Response(204)),
    )
    WebhookEndpointFactory.create()


def _body() -> str:
    """Return the text of the one queued delivery."""
    return WebhookDelivery.objects.get().body


def test_the_lock_recap_counts_picks_and_missed_locks() -> None:
    """The recap counts recent picks, their games and models, and misses."""
    PickFactory.create_batch(2)
    MissedLockFactory.create()
    assert lock_recap() == 1
    assert _body() == "2 picks locked across 2 games from 2 models. 1 lock missed."


def test_the_lock_recap_ignores_old_and_voided_picks() -> None:
    """Only the last day's live picks count; an empty day sends nothing."""
    PickFactory.create(voided_at=timezone.now(), void_reason="cancelled")
    old = PickFactory.create()
    Pick.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=3))
    assert lock_recap() == 0
    assert WebhookDelivery.objects.count() == 0


def test_the_lock_recap_is_sent_once_a_day() -> None:
    """Running the task twice on one day tells the endpoint once."""
    PickFactory.create()
    assert send_lock_recap.enqueue().return_value == 1
    assert send_lock_recap.enqueue().return_value == 0


def test_the_grading_recap_names_the_best_public_model() -> None:
    """The best model is named only if it is public and has enough games."""
    public = PredictiveModelFactory.create(
        name="Public Pete", visibility=Visibility.INSTANCE_PUBLIC
    )
    private = PredictiveModelFactory.create(
        name="Secret Sam", visibility=Visibility.LINK_ONLY
    )
    now = timezone.now()
    for model, count in ((public, 5), (private, 6)):
        for _ in range(count):
            game = GameFactory.create(start_date=now - timedelta(hours=10))
            GradeResultFactory.create(pick__model=model, pick__game=game)
    assert grading_recap(now) == 1
    body = _body()
    assert "11 of 11 picks were right (100%)." in body
    assert "Best: Public Pete, 5 of 5." in body
    assert "Secret Sam" not in body


def test_the_grading_recap_skips_a_quiet_weekend() -> None:
    """With nothing graded recently nothing is sent."""
    assert grading_recap() == 0
    assert send_grading_recap.enqueue().return_value == 0


def test_the_recap_link_is_a_full_url() -> None:
    """The delivered payload links to the predictions page on this site."""
    PickFactory.create()
    lock_recap()
    delivery = WebhookDelivery.objects.get()
    assert delivery.link == "/predictions/"
    assert json.loads(json.dumps({"link": delivery.link}))["link"] == "/predictions/"
