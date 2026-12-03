"""Tests for staff deactivating and reactivating accounts."""

import pytest
from django.core.exceptions import PermissionDenied
from django.test import Client
from django.urls import reverse

from accounts.models import User
from accounts.services.deactivation import deactivate_users, reactivate_users
from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD

pytestmark = pytest.mark.django_db

CHANGELIST = "admin:accounts_user_changelist"


def test_deactivating_keeps_the_user_and_blocks_sign_in(client: Client) -> None:
    """The row survives, the session dies and sign-in is refused."""
    staff = UserFactory.create(staff=True)
    member = UserFactory.create()
    client.force_login(member)
    assert deactivate_users(staff, [member]) == 1
    member.refresh_from_db()
    assert not member.is_active
    assert client.get(reverse("accounts:profile")).status_code == 302
    assert not Client().login(username=member.username, password=DEFAULT_PASSWORD)


def test_reactivating_restores_access() -> None:
    """A reactivated user can sign in again."""
    staff = UserFactory.create(staff=True)
    member = UserFactory.create(is_active=False)
    assert reactivate_users(staff, [member]) == 1
    assert Client().login(username=member.username, password=DEFAULT_PASSWORD)


def test_staff_cannot_deactivate_themselves() -> None:
    """Self-deactivation is refused and nothing changes."""
    staff = UserFactory.create(staff=True)
    with pytest.raises(PermissionDenied):
        deactivate_users(staff, [staff])
    staff.refresh_from_db()
    assert staff.is_active


def test_only_superusers_deactivate_superusers() -> None:
    """Plain staff are refused, superusers are allowed."""
    target = UserFactory.create(superuser=True)
    with pytest.raises(PermissionDenied):
        deactivate_users(UserFactory.create(staff=True), [target])
    assert deactivate_users(UserFactory.create(superuser=True), [target]) == 1


def test_admin_action_deactivates(client: Client) -> None:
    """The changelist action switches the selected user off."""
    client.force_login(UserFactory.create(superuser=True))
    member = UserFactory.create()
    response = client.post(
        reverse(CHANGELIST),
        {"action": "deactivate", "_selected_action": [member.pk]},
        follow=True,
    )
    assert response.status_code == 200
    assert not User.objects.get(pk=member.pk).is_active


def test_admin_action_reports_refusals(client: Client) -> None:
    """Deactivating yourself shows an error instead of crashing."""
    admin = UserFactory.create(superuser=True)
    client.force_login(admin)
    response = client.post(
        reverse(CHANGELIST),
        {"action": "deactivate", "_selected_action": [admin.pk]},
        follow=True,
    )
    assert "cannot deactivate your own" in response.content.decode()
    assert User.objects.get(pk=admin.pk).is_active


def test_admin_action_reactivates(client: Client) -> None:
    """The reactivate action switches the user back on."""
    client.force_login(UserFactory.create(superuser=True))
    member = UserFactory.create(is_active=False)
    client.post(
        reverse(CHANGELIST),
        {"action": "reactivate", "_selected_action": [member.pk]},
    )
    assert User.objects.get(pk=member.pk).is_active


def test_staff_without_permission_cannot_run_the_action(client: Client) -> None:
    """The change permission gates the action."""
    client.force_login(UserFactory.create(staff=True))
    member = UserFactory.create()
    client.post(
        reverse(CHANGELIST),
        {"action": "deactivate", "_selected_action": [member.pk]},
    )
    assert User.objects.get(pk=member.pk).is_active
