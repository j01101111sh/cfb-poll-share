"""Tests for the model scorecard and bracket share images (#496)."""

from datetime import timedelta
from xml.etree import ElementTree

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.tests.support.clock import frozen_clock
from predictions.models import PredictiveModel
from predictions.services.bracket_build import create_bracket
from predictions.tests.factories import (
    GradeResultFactory,
    ModelSeasonSummaryFactory,
    PredictiveModelFactory,
)
from predictions.tests.support_brackets import NOW, build_world

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("recorded_manifest")]


def _login(user: User | None) -> Client:
    """Return a client signed in as ``user`` (anonymous when None), at ``NOW``."""
    client = Client()
    if user is not None:
        with frozen_clock(NOW):
            client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def _texts(content: bytes) -> list[str]:
    """Return every text string drawn in an SVG."""
    root = ElementTree.fromstring(content)
    return [t.text or "" for t in root.iter("{http://www.w3.org/2000/svg}text")]


def _graded_model() -> PredictiveModel:
    """Return a locked model with a graded season summary."""
    model = PredictiveModelFactory.create(
        first_locked_at=timezone.now() - timedelta(days=30), name="Sharp <b>Model"
    )
    ModelSeasonSummaryFactory.create(
        model=model,
        graded=10,
        su_correct=7,
        vegas_games=8,
        vegas_model_correct=5,
        vegas_baseline_correct=4,
    )
    GradeResultFactory.create(model=model, exclusion_reason="")
    return model


def test_scorecard_card_shows_record_and_baseline_in_words() -> None:
    """The model card has the straight-up record and a versus-Vegas row."""
    model = _graded_model()
    response = _login(UserFactory.create()).get(
        reverse("predictions:model-image", args=[model.slug])
    )
    assert response.status_code == 200
    texts = _texts(response.content)
    assert "7-3 (70%)" in texts
    assert any(t.startswith("Vegas (8 games)") for t in texts)
    assert "Sharp <b>Model" in texts  # parsed back: it was escaped, not markup
    assert b"<b>" not in response.content


def test_a_model_with_nothing_graded_has_no_picture() -> None:
    """Without graded picks there is nothing to share, so the answer is 404."""
    model = PredictiveModelFactory.create(first_locked_at=timezone.now())
    response = _login(UserFactory.create()).get(
        reverse("predictions:model-image", args=[model.slug])
    )
    assert response.status_code == 404


def test_model_image_permissions() -> None:
    """Signed-in members may fetch it; anonymous visitors are sent to sign in."""
    model = _graded_model()
    url = reverse("predictions:model-image", args=[model.slug])
    owner = model.owner
    for user, status in (
        (owner, 200),
        (UserFactory.create(), 200),
        (UserFactory.create(staff=True), 200),
        (None, 302),
    ):
        assert _login(user).get(url).status_code == status


def test_model_page_embeds_the_picture() -> None:
    """The scorecard section has the image, its alt text and the download link."""
    model = _graded_model()
    body = (
        _login(UserFactory.create())
        .get(reverse("predictions:model", args=[model.slug]))
        .content.decode()
    )
    assert f"/models/{model.slug}/image/" in body
    assert "Straight-up picks, 7-3 (70%)" in body


def test_bracket_card_lists_every_pick_and_the_champion() -> None:
    """The card has one row per game, the champion and the points line."""
    world = build_world()
    bracket = create_bracket(world.owner, world.model, world.field, now=NOW)
    with frozen_clock(NOW):
        response = _login(world.owner).get(
            reverse("predictions:bracket-image", args=[bracket.slug])
        )
    assert response.status_code == 200
    texts = _texts(response.content)
    assert sum(" over " in t for t in texts) == 11  # a 12-team bracket has 11 games
    assert any("Champion:" in t for t in texts)
    assert "Final" in texts


def test_bracket_image_permissions() -> None:
    """The picture follows the page: members only, owner or not."""
    world = build_world()
    bracket = create_bracket(world.owner, world.model, world.field, now=NOW)
    url = reverse("predictions:bracket-image", args=[bracket.slug])
    with frozen_clock(NOW):
        for user, status in (
            (world.owner, 200),
            (UserFactory.create(), 200),
            (UserFactory.create(staff=True), 200),
            (None, 302),
        ):
            assert _login(user).get(url).status_code == status


def test_bracket_page_embeds_the_picture_and_download() -> None:
    """The bracket page has the preview, alt text and the download links."""
    world = build_world()
    bracket = create_bracket(world.owner, world.model, world.field, now=NOW)
    with frozen_clock(NOW):
        body = (
            _login(world.owner)
            .get(reverse("predictions:bracket", args=[bracket.slug]))
            .content.decode()
        )
    assert f"/brackets/{bracket.slug}/image/" in body
    assert "Download SVG" in body
    assert "Download PNG" in body
