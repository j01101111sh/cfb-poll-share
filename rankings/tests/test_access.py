"""Ownership and visibility rules for rankings."""

import pytest
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied

from accounts.models import User
from accounts.tests.factories import UserFactory
from rankings.models import RankingConfig, Visibility
from rankings.services import access
from rankings.tests.factories import RankingConfigFactory

pytestmark = pytest.mark.django_db


@pytest.fixture
def owner() -> User:
    """Return the ranking owner."""
    return UserFactory.create()


@pytest.fixture
def other() -> User:
    """Return a signed-in member who owns nothing."""
    return UserFactory.create()


@pytest.fixture
def staff() -> User:
    """Return a staff member."""
    return UserFactory.create(staff=True)


@pytest.fixture
def public(owner: User) -> RankingConfig:
    """Return a listed ranking."""
    return RankingConfigFactory.create(
        owner=owner, visibility=Visibility.INSTANCE_PUBLIC
    )


@pytest.fixture
def unlisted(owner: User) -> RankingConfig:
    """Return a link-only ranking."""
    return RankingConfigFactory.create(owner=owner, visibility=Visibility.LINK_ONLY)


def test_owner_may_view_edit_and_delete(owner: User, unlisted: RankingConfig) -> None:
    """The owner has full control and cannot hide."""
    assert access.can_view(owner, unlisted)
    assert access.can_edit(owner, unlisted)
    assert access.can_delete(owner, unlisted)
    assert not access.can_hide(owner, unlisted)


def test_other_user_views_but_cannot_change(
    other: User, public: RankingConfig, unlisted: RankingConfig
) -> None:
    """Any signed-in member opens either kind by link, but cannot change it."""
    for config in (public, unlisted):
        assert access.can_view(other, config)
        assert not access.can_edit(other, config)
        assert not access.can_delete(other, config)
        assert not access.can_hide(other, config)
        with pytest.raises(PermissionDenied):
            access.require_edit(other, config)
        with pytest.raises(PermissionDenied):
            access.require_delete(other, config)


def test_staff_may_hide_but_not_edit_or_delete(
    staff: User, public: RankingConfig
) -> None:
    """Staff can hide a ranking but not change or delete it."""
    assert access.can_view(staff, public)
    assert access.can_hide(staff, public)
    assert not access.can_edit(staff, public)
    assert not access.can_delete(staff, public)


def test_anonymous_sees_nothing(public: RankingConfig, unlisted: RankingConfig) -> None:
    """Anonymous visitors cannot open, list or change anything."""
    for visitor in (AnonymousUser(), None):
        for config in (public, unlisted):
            assert not access.can_view(visitor, config)
            assert not access.can_edit(visitor, config)
            assert not access.can_delete(visitor, config)
            assert not access.can_hide(visitor, config)
            with pytest.raises(PermissionDenied):
                access.require_view(visitor, config)
        assert not access.listed_rankings(visitor).exists()
        assert not access.owned_rankings(visitor).exists()


def test_inactive_user_is_treated_as_signed_out(public: RankingConfig) -> None:
    """A deactivated account keeps no access, even as owner."""
    assert public.owner is not None
    inactive = UserFactory.create(is_active=False)
    public.owner = inactive
    assert not access.can_view(inactive, public)
    assert not access.can_edit(inactive, public)


def test_listed_rankings_exclude_link_only(
    other: User, public: RankingConfig, unlisted: RankingConfig
) -> None:
    """Lists, search and exports never include link-only rankings."""
    assert list(access.listed_rankings(other)) == [public]
    assert unlisted not in access.listed_rankings(unlisted.owner)


def test_owned_rankings_shows_own_link_only(
    owner: User, other: User, unlisted: RankingConfig
) -> None:
    """The owner's private page includes link-only rankings, nobody else's does."""
    assert list(access.owned_rankings(owner)) == [unlisted]
    assert not access.owned_rankings(other).exists()


def test_staff_hide_removes_from_lists_and_views(
    staff: User, owner: User, other: User, public: RankingConfig
) -> None:
    """A hidden ranking leaves lists and is closed to everyone but owner and staff."""
    access.set_hidden(staff, public, hidden=True)
    public.refresh_from_db()
    assert public.hidden_by_staff
    assert not access.listed_rankings(other).exists()
    assert not access.can_view(other, public)
    assert access.can_view(owner, public)
    assert access.can_view(staff, public)

    access.set_hidden(staff, public, hidden=False)
    public.refresh_from_db()
    assert list(access.listed_rankings(other)) == [public]


def test_hiding_does_not_change_config_hash(staff: User, public: RankingConfig) -> None:
    """Hiding is moderation, not part of the recipe."""
    before = public.config_hash
    access.set_hidden(staff, public, hidden=True)
    public.refresh_from_db()
    assert public.config_hash == before


@pytest.mark.parametrize("role", ["owner", "other", "anonymous"])
def test_only_staff_can_hide(
    role: str, owner: User, other: User, public: RankingConfig
) -> None:
    """Owner, other members and visitors are refused, and nothing changes."""
    actor = {"owner": owner, "other": other, "anonymous": AnonymousUser()}[role]
    with pytest.raises(PermissionDenied):
        access.set_hidden(actor, public, hidden=True)
    public.refresh_from_db()
    assert not public.hidden_by_staff


def test_deleted_owner_owns_nothing(other: User, public: RankingConfig) -> None:
    """After the owner's account is deleted, nobody inherits edit rights."""
    User.objects.filter(pk=public.owner_id).delete()
    public.refresh_from_db()
    assert public.owner_id is None
    assert not access.can_edit(other, public)
    assert access.can_view(other, public)
