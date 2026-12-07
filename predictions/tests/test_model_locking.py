"""Tests for locking, editing and forking predictive models."""

from datetime import timedelta

import pytest
from django.contrib import admin
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from predictions.exceptions import ModelLockedError
from predictions.models import PredictiveModel
from predictions.services.edit import update_model
from predictions.services.fork import fork_model
from predictions.services.lock import lock_model
from predictions.tests.factories import PredictiveModelFactory

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]


def _locked() -> PredictiveModel:
    """Create a model that has already been locked."""
    return PredictiveModelFactory.create(
        first_locked_at=timezone.now(), k=10.0, sigma=13.5
    )


def test_unlocked_model_changes_freely() -> None:
    """Before the first lock every field can change through save()."""
    model = PredictiveModelFactory.create()
    model.hfa_points = 4.0
    model.k = 9.0
    model.save()
    model.refresh_from_db()
    assert model.hfa_points == 4.0
    assert model.k == 9.0


def test_lock_model_sets_timestamp_once() -> None:
    """The first call locks; later calls keep the original time."""
    model = PredictiveModelFactory.create()
    assert lock_model(model) is True
    first = model.first_locked_at
    assert first is not None
    assert lock_model(model) is False
    model.refresh_from_db()
    assert model.first_locked_at == first


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("hfa_points", 1.0),
        ("k", 5.0),
        ("sigma", 9.0),
        ("config_snapshot", {"v": 1, "components": [{"stat": "x"}]}),
        ("config_hash", "0" * 64),
        ("first_locked_at", None),
    ],
)
def test_save_rejects_frozen_fields(field: str, value: object) -> None:
    """save() refuses each frozen field on a locked model."""
    model = _locked()
    setattr(model, field, value)
    with pytest.raises(ModelLockedError) as caught:
        model.save()
    assert field in caught.value.fields


def test_save_allows_presentation_fields() -> None:
    """Name, description and visibility stay editable after locking."""
    model = _locked()
    model.name = "Renamed"
    model.description = "Why it exists"
    model.visibility = "instance_public"
    model.save()
    model.refresh_from_db()
    assert (model.name, model.description, model.visibility) == (
        "Renamed",
        "Why it exists",
        "instance_public",
    )


def test_save_update_fields_ignores_unsaved_frozen_changes() -> None:
    """A narrow update_fields save is judged only on the fields it writes."""
    model = _locked()
    model.hfa_points = 1.0
    model.name = "Narrow"
    model.save(update_fields=["name"])
    assert PredictiveModel.objects.get(pk=model.pk).name == "Narrow"


def test_stale_copy_cannot_bypass_the_lock() -> None:
    """An instance loaded before the lock is still refused after it."""
    stale = PredictiveModelFactory.create()
    lock_model(PredictiveModel.objects.get(pk=stale.pk))
    stale.hfa_points = 7.0
    with pytest.raises(ModelLockedError):
        stale.save()


def test_trigger_rejects_bulk_update() -> None:
    """QuerySet.update() skips save(), but the trigger still refuses."""
    model = _locked()
    with pytest.raises(IntegrityError), transaction.atomic():
        PredictiveModel.objects.filter(pk=model.pk).update(hfa_points=9.0)
    with pytest.raises(IntegrityError), transaction.atomic():
        PredictiveModel.objects.filter(pk=model.pk).update(first_locked_at=None)
    model.refresh_from_db()
    assert model.hfa_points == 2.5


def test_trigger_allows_bulk_update_of_name_and_unlocked_rows() -> None:
    """The trigger only guards frozen fields of locked rows."""
    locked = _locked()
    open_model = PredictiveModelFactory.create()
    PredictiveModel.objects.filter(pk=locked.pk).update(name="New")
    PredictiveModel.objects.filter(pk=open_model.pk).update(hfa_points=6.0, k=3.0)
    locked.refresh_from_db()
    open_model.refresh_from_db()
    assert locked.name == "New"
    assert open_model.hfa_points == 6.0


def test_update_model_service_rules() -> None:
    """The owner edits freely before the lock; afterwards only presentation."""
    model = PredictiveModelFactory.create()
    owner = model.owner
    assert owner is not None
    update_model(owner, model, hfa_points=3.5, name="Better")
    assert model.hfa_points == 3.5
    snapshot = {"v": 1, "components": [{"stat": "ppg"}]}
    update_model(owner, model, config_snapshot=snapshot)
    assert model.config_snapshot == snapshot
    assert len(model.config_hash) == 64
    lock_model(model)
    update_model(owner, model, description="Notes", visibility="instance_public")
    with pytest.raises(ModelLockedError):
        update_model(owner, model, hfa_points=1.0)
    assert model.hfa_points == 3.5


def test_update_model_validates_and_checks_owner() -> None:
    """Out-of-range HFA is invalid; other members are refused."""
    model = PredictiveModelFactory.create()
    owner = model.owner
    assert owner is not None
    with pytest.raises(ValidationError):
        update_model(owner, model, hfa_points=99.0)
    with pytest.raises(PermissionDenied):
        update_model(UserFactory.create(), model, name="Nope")


def test_fork_creates_next_version() -> None:
    """Forking a locked model makes v2 with parent set; v1 is untouched."""
    parent = _locked()
    owner = parent.owner
    assert owner is not None
    fork = fork_model(owner, parent, hfa_points=3.0)
    assert fork.slug == f"{parent.base_slug}-v2"
    assert fork.version == 2
    assert fork.parent == parent
    assert fork.hfa_points == 3.0
    assert fork.k == parent.k
    assert fork.first_locked_at is None
    assert fork.created_at > parent.created_at
    parent.refresh_from_db()
    assert parent.hfa_points == 2.5
    assert parent.retired_at is None
    third = fork_model(owner, parent)
    assert third.slug == f"{parent.base_slug}-v3"


def test_fork_with_new_recipe_clears_fit() -> None:
    """A changed recipe drops the parent's k and sigma so they refit."""
    parent = _locked()
    owner = parent.owner
    assert owner is not None
    fork = fork_model(owner, parent, config_snapshot={"v": 1, "components": []})
    assert fork.k is None
    assert fork.sigma is None
    assert fork.config_hash != parent.config_hash or parent.config_snapshot == {
        "v": 1,
        "components": [],
    }


def test_fork_requires_lock_and_owner() -> None:
    """Unlocked models are edited, not forked; strangers cannot fork."""
    open_model = PredictiveModelFactory.create()
    assert open_model.owner is not None
    with pytest.raises(ValidationError):
        fork_model(open_model.owner, open_model)
    locked = _locked()
    with pytest.raises(PermissionDenied):
        fork_model(UserFactory.create(), locked)


def test_admin_freezes_locked_fields() -> None:
    """The admin makes frozen fields read-only on a locked model only."""
    model_admin = admin.site._registry[PredictiveModel]
    request = type("R", (), {})()
    locked = _locked()
    open_model = PredictiveModelFactory.create()
    assert "hfa_points" in model_admin.get_readonly_fields(request, locked)  # ty: ignore[invalid-argument-type]  # stub request
    assert "hfa_points" not in model_admin.get_readonly_fields(request, open_model)  # ty: ignore[invalid-argument-type]  # stub request


def test_admin_post_cannot_change_locked_model() -> None:
    """A staff member's admin POST edits the name but not the frozen HFA."""
    staff = UserFactory.create(is_staff=True, is_superuser=True)
    client = Client()
    client.login(username=staff.get_username(), password=DEFAULT_PASSWORD)
    model = _locked()
    url = reverse("admin:predictions_predictivemodel_change", args=[model.pk])
    response = client.post(
        url,
        {
            "owner": model.owner_id,
            "name": "Admin name",
            "description": "",
            "base_slug": model.base_slug,
            "version": model.version,
            "hfa_points": "9",
            "visibility": model.visibility,
        },
    )
    assert response.status_code == 302
    model.refresh_from_db()
    assert model.name == "Admin name"
    assert model.hfa_points == 2.5
    assert model.created_at < timezone.now() + timedelta(seconds=1)


def test_pick_generation_locks_the_model_and_freezes_parameters() -> None:
    """The first pick run stores k and sigma, then locks; later edits are refused."""
    from predictions.services.picks import generate_picks
    from predictions.tests.test_picks import NOW, _upcoming, _world

    fixture, model = _world()
    _upcoming(fixture, "Alpha", "Bravo")
    assert model.first_locked_at is None
    generate_picks(model, now=NOW)
    model.refresh_from_db()
    assert model.first_locked_at is not None
    assert model.k is not None
    assert model.params_fitted is not None
    model.k = 99.0
    with pytest.raises(ModelLockedError):
        model.save()
    model.refresh_from_db()
    with pytest.raises(IntegrityError), transaction.atomic():
        PredictiveModel.objects.filter(pk=model.pk).update(params_fitted=True)
