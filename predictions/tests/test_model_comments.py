"""Tests for comments on a predictive model's page."""

import pytest
from django.core.cache import cache
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from predictions.models import ModelComment, ModelCommentReport, PredictiveModel
from predictions.services import comments
from predictions.tests.factories import ModelCommentFactory, PredictiveModelFactory

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("recorded_manifest"),
]


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    """Start each test with empty rate-limit counters."""
    cache.clear()


def _as(client: Client, **traits: bool) -> Client:
    """Sign ``client`` in as a new user with ``traits``."""
    user = UserFactory.create(**traits)
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def _as_user(client: Client, user: object) -> Client:
    """Sign ``client`` in as an existing user."""
    client.login(
        username=getattr(user, "username"),  # noqa: B009  # a User
        password=DEFAULT_PASSWORD,
    )
    return client


def _post(client: Client, model: PredictiveModel, **data: object) -> None:
    """POST a comment to ``model``."""
    client.post(reverse("predictions:comment-post", args=[model.slug]), data)


def test_member_comments_on_a_locked_model_and_it_stays_locked(client: Client) -> None:
    """A comment on a locked model is saved and the model is untouched."""
    model = PredictiveModelFactory.create(first_locked_at=timezone.now())
    before = (model.config_hash, model.first_locked_at)
    _post(_as(client), model, body="  Nice model  ")
    comment = ModelComment.objects.get()
    assert comment.body == "Nice model"
    model.refresh_from_db()
    assert (model.config_hash, model.first_locked_at) == before


def test_page_shows_comment_to_members(client: Client) -> None:
    """The model page lists a comment and the form."""
    comment = ModelCommentFactory.create(body="Great picks")
    response = _as(client).get(
        reverse("predictions:model", args=[comment.model.slug]) + "?tab=activity"
    )
    assert b"Great picks" in response.content
    assert b"Add a comment" in response.content


@pytest.mark.parametrize("body", ["", "   ", "x" * 2001])
def test_bad_body_is_refused(client: Client, body: str) -> None:
    """Blank and over-long comments are not saved."""
    _post(_as(client), PredictiveModelFactory.create(), body=body)
    assert not ModelComment.objects.exists()


def test_anonymous_cannot_post_or_see(client: Client) -> None:
    """Anonymous visitors are sent to sign in."""
    model = PredictiveModelFactory.create()
    response = client.post(
        reverse("predictions:comment-post", args=[model.slug]), {"body": "hi"}
    )
    assert response.status_code == 302
    assert not ModelComment.objects.exists()


def test_reply_attaches_to_top_level_comment(client: Client) -> None:
    """A reply is stored under its parent and replies do not nest."""
    parent = ModelCommentFactory.create()
    client = _as(client)
    _post(client, parent.model, body="Reply", parent=parent.pk)
    reply = ModelComment.objects.get(parent=parent)
    _post(client, parent.model, body="Nested", parent=reply.pk)
    assert ModelComment.objects.count() == 2


def test_reply_to_comment_on_another_model_is_refused(client: Client) -> None:
    """A parent must belong to the same model."""
    parent = ModelCommentFactory.create()
    _post(_as(client), PredictiveModelFactory.create(), body="x", parent=parent.pk)
    assert ModelComment.objects.count() == 1


def test_rate_limit_stops_a_flood(client: Client) -> None:
    """The eleventh comment in the window is refused."""
    model = PredictiveModelFactory.create()
    client = _as(client)
    for n in range(12):
        _post(client, model, body=f"c{n}")
    assert ModelComment.objects.count() == comments.COMMENT_LIMIT.max_failures


def test_comments_off_blocks_posting_and_owner_can_toggle(client: Client) -> None:
    """The owner turns comments off; members can no longer post."""
    model = PredictiveModelFactory.create()
    owner = _as_user(Client(), model.owner)
    owner.post(reverse("predictions:comments-toggle", args=[model.slug]), {})
    model.refresh_from_db()
    assert model.comments_enabled is False
    _post(_as(client), model, body="hello")
    assert not ModelComment.objects.exists()
    owner.post(
        reverse("predictions:comments-toggle", args=[model.slug]), {"enabled": "1"}
    )
    model.refresh_from_db()
    assert model.comments_enabled is True


@pytest.mark.parametrize("traits", [{}, {"staff": True}])
def test_toggle_is_owner_only(client: Client, traits: dict[str, bool]) -> None:
    """Other members and staff cannot turn comments off."""
    model = PredictiveModelFactory.create()
    response = _as(client, **traits).post(
        reverse("predictions:comments-toggle", args=[model.slug]), {}
    )
    assert response.status_code == 403


def _act(client: Client, comment: ModelComment, action: str) -> int:
    """POST ``action`` on ``comment`` and return the status code."""
    return client.post(
        reverse(
            "predictions:comment-action", args=[comment.model.slug, comment.pk, action]
        )
    ).status_code


def test_owner_hides_and_others_stop_seeing_it(client: Client) -> None:
    """A hidden comment shows to the owner but not to other members."""
    comment = ModelCommentFactory.create(body="Rude words")
    url = reverse("predictions:model", args=[comment.model.slug]) + "?tab=activity"
    owner = _as_user(Client(), comment.model.owner)
    assert _act(owner, comment, "hide") == 302
    assert b"Rude words" in owner.get(url).content
    assert b"Rude words" not in _as(client).get(url).content
    assert _act(owner, comment, "unhide") == 302
    comment.refresh_from_db()
    assert comment.hidden_at is None


def test_hidden_parent_hides_replies(client: Client) -> None:
    """Replies under a hidden comment are hidden with it."""
    parent = ModelCommentFactory.create(hidden_at=timezone.now())
    ModelCommentFactory.create(model=parent.model, parent=parent, body="Under it")
    response = _as(client).get(
        reverse("predictions:model", args=[parent.model.slug]) + "?tab=activity"
    )
    assert b"Under it" not in response.content


def test_owner_and_staff_delete_others_cannot(client: Client) -> None:
    """Delete is for the model owner and staff only."""
    comment = ModelCommentFactory.create()
    assert _act(_as(client), comment, "delete") == 403
    assert _act(_as(Client(), staff=True), comment, "delete") == 302
    assert not ModelComment.objects.exists()
    other = ModelCommentFactory.create()
    assert _act(_as_user(Client(), other.model.owner), other, "delete") == 302


def test_author_cannot_hide_on_someone_elses_model(client: Client) -> None:
    """Writing a comment gives no moderation rights."""
    comment = ModelCommentFactory.create()
    assert _act(_as_user(client, comment.author), comment, "hide") == 403


def test_report_once_per_member(client: Client) -> None:
    """A second report by the same member changes nothing."""
    comment = ModelCommentFactory.create()
    client = _as(client)
    assert _act(client, comment, "report") == 302
    assert _act(client, comment, "report") == 302
    assert ModelCommentReport.objects.count() == 1


def test_report_count_is_shown_to_owner_only(client: Client) -> None:
    """The owner sees the number of reports; other members do not."""
    comment = ModelCommentFactory.create()
    _act(_as(Client()), comment, "report")
    url = reverse("predictions:model", args=[comment.model.slug]) + "?tab=activity"
    owner = _as_user(Client(), comment.model.owner)
    assert b"1 report" in owner.get(url).content
    assert b"1 report" not in _as(client).get(url).content


def test_unknown_action_and_anonymous_action(client: Client) -> None:
    """An unknown action is a 404; anonymous visitors are redirected."""
    comment = ModelCommentFactory.create()
    assert _act(_as(client), comment, "nuke") == 404
    assert _act(Client(), comment, "report") == 302


def test_deleted_author_keeps_comment() -> None:
    """Deleting an account leaves the comment, with no author."""
    comment = ModelCommentFactory.create()
    assert comment.author is not None
    comment.author.delete()
    comment.refresh_from_db()
    assert comment.author is None


def test_owner_can_turn_comments_off_on_a_locked_model() -> None:
    """``comments_enabled`` is not a frozen field, so a locked model accepts it."""
    model = PredictiveModelFactory.create(first_locked_at=timezone.now())
    comments.set_comments_enabled(model.owner, model, False)
    model.refresh_from_db()
    assert model.comments_enabled is False
