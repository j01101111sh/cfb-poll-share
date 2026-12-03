"""Tests for the custom ``accounts.User`` model."""

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model

from accounts.models import User
from accounts.tests.factories import UserFactory


def test_auth_user_model_setting_points_at_accounts_user() -> None:
    """``AUTH_USER_MODEL`` names the accounts app's model."""
    assert settings.AUTH_USER_MODEL == "accounts.User"


def test_get_user_model_returns_the_custom_model() -> None:
    """Django's auth machinery resolves to ``accounts.User``."""
    assert get_user_model() is User


def test_display_name_is_optional() -> None:
    """A user without a display name still passes validation."""
    field = User._meta.get_field("display_name")
    assert field.blank


def test_public_name_prefers_display_name() -> None:
    """The display name is shown when one is set."""
    user = UserFactory.build(username="jdoe", display_name="Jane Doe")
    assert user.public_name == "Jane Doe"
    assert str(user) == "Jane Doe"


def test_public_name_falls_back_to_username() -> None:
    """With no display name, the username is shown instead."""
    user = UserFactory.build(username="jdoe", display_name="")
    assert user.public_name == "jdoe"
    assert str(user) == "jdoe"


@pytest.mark.django_db
def test_invited_by_defaults_to_none() -> None:
    """A user made without an inviter has a null ``invited_by``."""
    user = UserFactory.create()
    user.refresh_from_db()
    assert user.invited_by is None


@pytest.mark.django_db
def test_inviter_lists_the_users_they_invited() -> None:
    """``invited_users`` is the reverse of ``invited_by``."""
    inviter = UserFactory.create()
    invitee = UserFactory.create(invited_by=inviter)
    invitee.full_clean()
    assert list(inviter.invited_users.all()) == [invitee]


@pytest.mark.django_db
def test_deleting_the_inviter_keeps_the_invitee() -> None:
    """Deleting an inviter clears ``invited_by`` instead of deleting invitees."""
    inviter = UserFactory.create()
    invitee = UserFactory.create(invited_by=inviter)
    inviter.delete()
    invitee.refresh_from_db()
    assert invitee.invited_by is None
