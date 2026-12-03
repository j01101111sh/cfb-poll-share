"""Tests for ``UserFactory``."""

import pytest
from django.contrib.auth import get_user_model
from django.test import Client

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD

pytestmark = pytest.mark.django_db


def test_default_user_is_active_and_unprivileged() -> None:
    """A plain factory user can log in but is neither staff nor superuser."""
    user = UserFactory.create()
    assert user.is_active
    assert not user.is_staff
    assert not user.is_superuser


def test_users_get_unique_usernames_and_emails() -> None:
    """Two factory users never collide on username or email."""
    first, second = UserFactory.create_batch(2)
    assert first.username != second.username
    assert first.email != second.email
    assert get_user_model().objects.count() == 2


def test_staff_trait_sets_staff_only() -> None:
    """``staff=True`` makes a staff user who is not a superuser."""
    user = UserFactory.create(staff=True)
    assert user.is_staff
    assert not user.is_superuser


def test_superuser_trait_sets_both_flags() -> None:
    """``superuser=True`` makes a staff superuser."""
    user = UserFactory.create(superuser=True)
    assert user.is_staff
    assert user.is_superuser


def test_password_is_hashed_and_usable_for_login(client: Client) -> None:
    """The shared test password is stored hashed and logs the user in."""
    user = UserFactory.create()
    assert user.password != DEFAULT_PASSWORD
    assert client.login(username=user.username, password=DEFAULT_PASSWORD)


def test_build_does_not_touch_the_database() -> None:
    """``UserFactory.build`` returns an unsaved user."""
    user = UserFactory.build()
    assert user.pk is None
    assert get_user_model().objects.count() == 0
