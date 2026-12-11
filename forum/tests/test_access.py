"""Tests for forum access rules and posting guards."""

from datetime import timedelta

import pytest
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied
from django.utils import timezone

from accounts.tests.factories import UserFactory
from forum.services import access
from forum.tests.factories import ThreadFactory

pytestmark = pytest.mark.django_db


def test_anonymous_cannot_read_or_post() -> None:
    """Signed-out visitors can do nothing."""
    anon = AnonymousUser()
    assert not access.can_read(anon)
    assert access.posting_block_reason(anon) == access.NOT_SIGNED_IN_MESSAGE


def test_hidden_thread_is_staff_only() -> None:
    """A hidden thread is open to staff and nobody else."""
    thread = ThreadFactory.create(is_hidden=True)
    assert not access.can_view_thread(UserFactory.create(), thread)
    assert access.can_view_thread(UserFactory.create(staff=True), thread)


def test_locked_thread_blocks_replies_even_for_staff() -> None:
    """Staff unlock a thread instead of posting into it."""
    thread = ThreadFactory.create(is_locked=True)
    assert (
        access.posting_block_reason(UserFactory.create(), thread)
        == access.LOCKED_MESSAGE
    )
    staff = UserFactory.create(staff=True)
    assert access.posting_block_reason(staff, thread) == access.LOCKED_MESSAGE


def test_new_account_must_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    """An account younger than the minimum cannot post; an older one can."""
    monkeypatch.setenv("FORUM_MIN_ACCOUNT_AGE_MINUTES", "30")
    fresh = UserFactory.create()
    reason = access.posting_block_reason(fresh)
    assert reason is not None
    assert "30 minutes" in reason
    old = UserFactory.create(date_joined=timezone.now() - timedelta(minutes=31))
    assert access.posting_block_reason(old) is None
    assert access.posting_block_reason(UserFactory.create(staff=True)) is None


def test_zero_minimum_age_turns_guard_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """0 minutes means no wait."""
    monkeypatch.setenv("FORUM_MIN_ACCOUNT_AGE_MINUTES", "0")
    assert access.posting_block_reason(UserFactory.create()) is None


def test_hourly_limit_blocks_then_staff_are_exempt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """After the allowed posts a member is blocked; staff never are."""
    monkeypatch.setenv("FORUM_MAX_POSTS_PER_HOUR", "2")
    monkeypatch.setenv("FORUM_MIN_ACCOUNT_AGE_MINUTES", "0")
    user, staff = UserFactory.create(), UserFactory.create(staff=True)
    for _ in range(2):
        assert access.posting_block_reason(user) is None
        access.record_post(user)
        access.record_post(staff)
    assert access.posting_block_reason(user) == (
        "You are posting too fast. Wait a while and try again."
    )
    assert access.posting_block_reason(staff) is None


def test_require_moderator() -> None:
    """Only staff pass; everyone else gets PermissionDenied."""
    access.require_moderator(UserFactory.create(staff=True))
    with pytest.raises(PermissionDenied):
        access.require_moderator(UserFactory.create())
    with pytest.raises(PermissionDenied):
        access.require_moderator(AnonymousUser())
