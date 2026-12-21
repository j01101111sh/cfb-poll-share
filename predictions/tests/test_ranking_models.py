"""Tests for the models listed on a ranking's page."""

from datetime import timedelta

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from predictions.services.ranking_models import models_from_ranking
from predictions.tests.factories import PredictiveModelFactory
from rankings.models import RankingConfig, Visibility
from rankings.tests.factories import RankingConfigFactory

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]


def _ranking() -> RankingConfig:
    """Return a public ranking."""
    return RankingConfigFactory.create(visibility=Visibility.INSTANCE_PUBLIC)


def _login(client: Client, user: User) -> Client:
    """Sign ``client`` in as ``user``."""
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def test_lists_public_models_and_the_viewers_own() -> None:
    """Public models and the viewer's own link-only one are listed; others' are not."""
    config = _ranking()
    viewer = UserFactory.create()
    public = PredictiveModelFactory.create(
        source_ranking=config, visibility=Visibility.INSTANCE_PUBLIC
    )
    mine = PredictiveModelFactory.create(source_ranking=config, owner=viewer)
    PredictiveModelFactory.create(source_ranking=config)
    PredictiveModelFactory.create(
        visibility=Visibility.INSTANCE_PUBLIC
    )  # another ranking's model
    rows = models_from_ranking(viewer, config)
    assert {row.model.pk for row in rows} == {public.pk, mine.pk}


def test_anonymous_viewer_sees_none() -> None:
    """An anonymous viewer gets an empty list."""
    config = _ranking()
    PredictiveModelFactory.create(
        source_ranking=config, visibility=Visibility.INSTANCE_PUBLIC
    )
    assert models_from_ranking(None, config) == []


def test_retired_models_come_last_and_state_is_labelled() -> None:
    """Live models precede retired ones, each labelled by its state."""
    config = _ranking()
    viewer = UserFactory.create()
    retired = PredictiveModelFactory.create(
        source_ranking=config, owner=viewer, retired_at=timezone.now()
    )
    live = PredictiveModelFactory.create(source_ranking=config, owner=viewer)
    rows = models_from_ranking(viewer, config)
    assert [row.model.pk for row in rows] == [live.pk, retired.pk]
    assert [row.state for row in rows] == ["Not locked yet", "Retired"]


def test_locked_state_label() -> None:
    """A locked model is labelled Locked."""
    config = _ranking()
    viewer = UserFactory.create()
    PredictiveModelFactory.create(
        source_ranking=config,
        owner=viewer,
        first_locked_at=timezone.now() - timedelta(days=1),
    )
    assert models_from_ranking(viewer, config)[0].state == "Locked"


def test_query_count_does_not_grow_with_models() -> None:
    """Listing many models costs one query."""
    config = _ranking()
    viewer = UserFactory.create()
    PredictiveModelFactory.create_batch(5, source_ranking=config, owner=viewer)
    with CaptureQueriesContext(connection) as queries:
        models_from_ranking(viewer, config)
    assert len(queries) == 1


def test_ranking_page_links_to_models(client: Client) -> None:
    """The ranking page shows a link to each visible model and hides the rest."""
    config = _ranking()
    viewer = UserFactory.create()
    shown = PredictiveModelFactory.create(
        source_ranking=config, visibility=Visibility.INSTANCE_PUBLIC
    )
    hidden = PredictiveModelFactory.create(source_ranking=config)
    response = _login(client, viewer).get(
        reverse("rankings:detail", kwargs={"slug": config.slug}) + "?tab=models"
    )
    body = response.content.decode()
    assert response.status_code == 200
    assert reverse("predictions:model", args=[shown.slug]) in body
    assert reverse("predictions:model", args=[hidden.slug]) not in body


def test_ranking_page_without_models_has_no_section(client: Client) -> None:
    """A ranking with no models shows no such section."""
    config = _ranking()
    response = _login(client, UserFactory.create()).get(
        reverse("rankings:detail", kwargs={"slug": config.slug})
    )
    assert "Models built from this ranking" not in response.content.decode()


def test_anonymous_ranking_page_redirects_to_login(client: Client) -> None:
    """The ranking page still requires sign-in, so no model is exposed."""
    config = _ranking()
    PredictiveModelFactory.create(
        source_ranking=config, visibility=Visibility.INSTANCE_PUBLIC
    )
    response = client.get(reverse("rankings:detail", kwargs={"slug": config.slug}))
    assert response.status_code == 302
