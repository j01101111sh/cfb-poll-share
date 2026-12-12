"""Tests for notifications about models: comments, reports and grading."""

import pytest
from django.core.cache import cache

from accounts.models import Notification, NotificationKind, NotificationPreference
from accounts.tests.factories import UserFactory
from predictions.services import comments
from predictions.services.grading_notices import notify_graded
from predictions.tests.factories import (
    ModelCommentFactory,
    PickFactory,
    PredictiveModelFactory,
)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    """Start each test with empty rate-limit counters."""
    cache.clear()


def test_a_comment_notifies_the_owner() -> None:
    """The owner is told when someone else comments on their model."""
    model = PredictiveModelFactory.create()
    commenter = UserFactory.create()
    comments.post_comment(commenter, model, "Nice model")
    note = Notification.objects.get()
    assert note.recipient == model.owner
    assert note.kind == NotificationKind.MODEL_COMMENT
    assert commenter.public_name in note.title


def test_the_owner_commenting_on_their_own_model_tells_nobody() -> None:
    """You are never notified of your own action."""
    model = PredictiveModelFactory.create()
    assert model.owner is not None
    comments.post_comment(model.owner, model, "Note to self")
    assert Notification.objects.count() == 0


def test_a_reply_notifies_the_comment_author_and_the_owner() -> None:
    """A reply from the owner tells the original commenter."""
    model = PredictiveModelFactory.create()
    assert model.owner is not None
    parent = ModelCommentFactory.create(model=model)
    comments.post_comment(model.owner, model, "Thanks!", parent_id=parent.pk)
    note = Notification.objects.get()
    assert note.recipient == parent.author


def test_a_report_notifies_the_owner() -> None:
    """The owner learns that a comment on their model was reported."""
    model = PredictiveModelFactory.create()
    comment = ModelCommentFactory.create(model=model)
    comments.report_comment(UserFactory.create(), comment)
    note = Notification.objects.get()
    assert (note.recipient, note.kind) == (model.owner, NotificationKind.COMMENT_REPORT)


def test_a_member_who_turned_comments_off_is_not_notified() -> None:
    """The owner's preference is honoured."""
    model = PredictiveModelFactory.create()
    NotificationPreference.objects.create(
        user=model.owner, kind=NotificationKind.MODEL_COMMENT, enabled=False
    )
    comments.post_comment(UserFactory.create(), model, "Hello")
    assert Notification.objects.count() == 0


def test_grading_sends_one_notification_per_model() -> None:
    """Several graded picks of one model make one notification with the count."""
    model = PredictiveModelFactory.create()
    picks = [PickFactory.create(model=model) for _ in range(2)]
    PickFactory.create()
    sent = notify_graded(pick.game_id for pick in picks)
    assert sent == 1
    note = Notification.objects.get()
    assert note.recipient == model.owner
    assert "2 picks graded" in note.title


def test_grading_nothing_sends_nothing() -> None:
    """An empty batch is a no-op."""
    assert notify_graded([]) == 0
