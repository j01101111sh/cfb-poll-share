"""Tests for the append-only model audit log (E8-09)."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib import admin
from django.db import connection, transaction
from django.db.utils import DatabaseError
from django.test import Client, RequestFactory
from django.urls import reverse
from django.utils import timezone

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.tests.support.clock import frozen_clock
from predictions.exceptions import AuditLogImmutableError
from predictions.models import AuditEventKind, ModelAuditEvent, Pick, PredictiveModel
from predictions.services.audit import all_picks_locked_before_kickoff, record_event
from predictions.services.classify import make_predictive
from predictions.services.fork import fork_model
from predictions.services.grading import grade_game
from predictions.services.lock import lock_model
from predictions.services.lock_sweep import run_lock_sweep
from predictions.services.schedule_changes import void_stale_picks
from predictions.services.score_hash import final_score_hash
from predictions.tests.factories import PickFactory, PredictiveModelFactory
from predictions.tests.support_locks import KICKOFF, LEAD, upcoming, world
from rankings.tests.factories import RankingComponentFactory, RankingConfigFactory
from stats.models import Game
from stats.tests.factories import GameFactory

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]

HOUR = timedelta(hours=1)


def _kinds(model: PredictiveModel) -> list[str]:
    """Return the kinds of ``model``'s events, oldest first."""
    return [e.kind for e in ModelAuditEvent.objects.filter(model=model)]


def test_classifying_records_an_event_with_the_actor() -> None:
    """Making a model predictive logs who did it and which recipe."""
    user = UserFactory.create()
    ranking = RankingConfigFactory.create(owner=user)
    RankingComponentFactory.create(config=ranking, weight=Decimal(1))
    model = make_predictive(user, ranking)
    event = ModelAuditEvent.objects.get(model=model)
    assert event.kind == AuditEventKind.CLASSIFIED
    assert event.actor_user_id == user.pk
    assert event.detail["config_hash"] == model.config_hash


def test_locking_is_recorded_once() -> None:
    """Only the call that locks the model writes an event."""
    model = PredictiveModelFactory.create()
    assert lock_model(model) is True
    assert lock_model(model) is False
    event = ModelAuditEvent.objects.get(model=model)
    assert event.kind == AuditEventKind.LOCKED
    assert event.occurred_at == model.first_locked_at


def test_forking_is_recorded_on_the_fork() -> None:
    """A fork's log names its parent."""
    parent = PredictiveModelFactory.create(
        first_locked_at=timezone.now(), k=10.0, sigma=13.5
    )
    assert parent.owner is not None
    fork = fork_model(parent.owner, parent)
    event = ModelAuditEvent.objects.get(model=fork)
    assert event.kind == AuditEventKind.FORKED
    assert event.related_model == parent
    assert event.actor_user_id == parent.owner.pk


def test_missed_lock_is_recorded_once() -> None:
    """A missed lock is logged when found, and not again by the next sweep."""
    fixture, model = world()
    game = upcoming(fixture)
    with frozen_clock(KICKOFF):
        run_lock_sweep()
        run_lock_sweep()
    event = ModelAuditEvent.objects.get(model=model, kind=AuditEventKind.MISSED_LOCK)
    assert event.game == game


def test_void_and_relock_are_recorded() -> None:
    """A postponement logs the void, then the second lock."""
    fixture, model = world()
    game = upcoming(fixture)
    with frozen_clock(KICKOFF - LEAD):
        run_lock_sweep()
    new_kickoff = KICKOFF + timedelta(days=1)
    Game.objects.filter(pk=game.pk).update(start_date=new_kickoff)
    with frozen_clock(KICKOFF - LEAD + HOUR / 2) as clock:
        run_lock_sweep()
        clock.move_to(new_kickoff - LEAD)
        run_lock_sweep()
    assert _kinds(model) == ["locked", "pick_voided", "relocked"]
    voided = ModelAuditEvent.objects.get(kind=AuditEventKind.PICK_VOIDED)
    assert voided.detail == {"reason": "postponed"}
    assert voided.game == game
    old_pick = Pick.objects.get(voided_at__isnull=False)
    new_pick = Pick.objects.get(voided_at__isnull=True)
    assert voided.pick == old_pick
    relocked = ModelAuditEvent.objects.get(kind=AuditEventKind.RELOCKED)
    assert relocked.pick == new_pick
    assert relocked.detail == {"lock_number": 2}


def test_void_without_a_sweep_is_recorded() -> None:
    """Voiding a cancelled game directly logs the void."""
    fixture, model = world()
    game = upcoming(fixture)
    with frozen_clock(KICKOFF - LEAD):
        run_lock_sweep()
    Game.objects.filter(pk=game.pk).update(cancelled=True)
    with frozen_clock(KICKOFF - LEAD + HOUR / 2):
        assert void_stale_picks() == 1
    assert ModelAuditEvent.objects.filter(
        model=model, kind=AuditEventKind.PICK_VOIDED
    ).exists()


def test_regrade_after_a_score_change_is_recorded_per_model() -> None:
    """Each model whose result changed gets a re-graded event."""
    game = GameFactory.create(completed=True, home_points=30, away_points=20)
    pick = PickFactory.create(game=game)
    other = PickFactory.create(game=game)
    for score in ((30, 20), (10, 20)):
        Game.objects.filter(pk=game.pk).update(
            home_points=score[0], away_points=score[1]
        )
        game.refresh_from_db()
        score_hash = final_score_hash(game)
        assert score_hash is not None
        grade_game(game, score_hash)
    events = ModelAuditEvent.objects.filter(kind=AuditEventKind.REGRADED)
    assert {e.model_id for e in events} == {pick.model_id, other.model_id}


def test_events_cannot_be_changed_or_deleted() -> None:
    """The model layer refuses every change; the database refuses raw SQL."""
    model = PredictiveModelFactory.create()
    event = record_event(model, AuditEventKind.CLASSIFIED)
    event.detail = {"x": 1}
    with pytest.raises(AuditLogImmutableError):
        event.save()
    with pytest.raises(AuditLogImmutableError):
        event.delete()
    with pytest.raises(AuditLogImmutableError):
        ModelAuditEvent.objects.update(kind=AuditEventKind.LOCKED)
    with pytest.raises(AuditLogImmutableError):
        ModelAuditEvent.objects.all().delete()
    for sql in (
        "UPDATE predictions_modelauditevent SET kind = 'locked'",
        "DELETE FROM predictions_modelauditevent",
    ):
        with pytest.raises(DatabaseError), transaction.atomic():
            connection.cursor().execute(sql)
    assert ModelAuditEvent.objects.get().kind == AuditEventKind.CLASSIFIED


def test_admin_is_read_only() -> None:
    """No add, change or delete permission, even for a superuser."""
    request = RequestFactory().get("/")
    request.user = UserFactory.create(is_staff=True, is_superuser=True)
    model_admin = admin.site._registry[ModelAuditEvent]
    event = record_event(PredictiveModelFactory.create(), AuditEventKind.LOCKED)
    assert not model_admin.has_add_permission(request)
    assert not model_admin.has_change_permission(request, event)
    assert not model_admin.has_delete_permission(request, event)


def test_scorecard_claim_needs_the_log_and_early_picks() -> None:
    """The claim holds only with a lock event and no pick made at or after kickoff."""
    fixture, model = world()
    upcoming(fixture)
    assert not all_picks_locked_before_kickoff(model)  # nothing yet
    with frozen_clock(KICKOFF - LEAD):
        run_lock_sweep()
    assert all_picks_locked_before_kickoff(model)
    ModelAuditEvent.objects.filter(model=model).first()  # log exists
    # A pick stamped after kickoff breaks the claim.
    pick = Pick.objects.get(model=model)
    Pick.objects.filter(pk=pick.pk).update(created_at=KICKOFF + HOUR)
    assert not all_picks_locked_before_kickoff(model)


def _signed_in(client: Client) -> None:
    """Sign in a member."""
    user = UserFactory.create()
    client.login(username=user.username, password=DEFAULT_PASSWORD)


def test_model_page_shows_the_claim_only_when_the_log_supports_it(
    client: Client,
) -> None:
    """The scorecard line appears after an early lock and goes with a late pick."""
    fixture, model = world()
    upcoming(fixture)
    _signed_in(client)
    url = reverse("predictions:model", args=[model.slug]) + "?tab=activity"
    assert "All picks locked before kickoff" not in client.get(url).content.decode()
    with frozen_clock(KICKOFF - LEAD):
        run_lock_sweep()
    page = client.get(url).content.decode()
    assert "All picks locked before kickoff" in page
    assert "Locked" in page
    Pick.objects.filter(model=model).update(created_at=KICKOFF + HOUR)
    assert "All picks locked before kickoff" not in client.get(url).content.decode()
