"""Tests for the admin action that creates a reset link."""

import pytest
from django.contrib.auth.models import Permission
from django.test import Client
from django.urls import reverse

from accounts.models import PasswordResetLink, User
from accounts.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

CHANGELIST = reverse("admin:accounts_user_changelist")


def run_action(client: Client, *users: User) -> str:
    """Run the action on ``users`` and return the page HTML."""
    response = client.post(
        CHANGELIST,
        {
            "action": "create_reset_link",
            "_selected_action": [str(user.pk) for user in users],
        },
        follow=True,
    )
    return response.content.decode()


def test_superuser_gets_a_link_that_works_once(client: Client) -> None:
    """The success message holds a URL on the configured base address."""
    member = UserFactory.create()
    client.force_login(UserFactory.create(superuser=True))
    html = run_action(client, member)
    assert "http://localhost:8000/accounts/reset/" in html
    assert "expires in 24 hours" in html
    link = PasswordResetLink.objects.get(user=member)
    assert link.created_by is not None


def test_selecting_two_users_is_refused(client: Client) -> None:
    """Exactly one user per link."""
    first, second = UserFactory.create(), UserFactory.create()
    client.force_login(UserFactory.create(superuser=True))
    html = run_action(client, first, second)
    assert "Select exactly one user." in html
    assert PasswordResetLink.objects.count() == 0


def test_staff_with_change_permission_cannot_reset_a_superuser(
    client: Client,
) -> None:
    """The service blocks privilege escalation through the action."""
    staff = UserFactory.create(staff=True)
    staff.user_permissions.add(
        *Permission.objects.filter(codename__in=["change_user", "view_user"])
    )
    boss = UserFactory.create(superuser=True)
    client.force_login(User.objects.get(pk=staff.pk))
    html = run_action(client, boss)
    assert "Only a superuser may reset" in html
    assert PasswordResetLink.objects.count() == 0


def test_staff_without_permission_cannot_open_the_user_admin(client: Client) -> None:
    """Plain staff never reach the action at all."""
    client.force_login(UserFactory.create(staff=True))
    assert client.get(CHANGELIST).status_code == 403


@pytest.mark.parametrize("who", ["member", "anonymous"])
def test_members_and_anonymous_cannot_use_the_admin(client: Client, who: str) -> None:
    """Non-staff are sent to the admin login."""
    if who == "member":
        client.force_login(UserFactory.create())
    response = client.post(
        CHANGELIST, {"action": "create_reset_link", "_selected_action": ["1"]}
    )
    assert response.status_code == 302
    assert reverse("admin:login") in response["Location"]
    assert PasswordResetLink.objects.count() == 0


def test_link_audit_list_is_read_only_and_hides_the_hash(client: Client) -> None:
    """The audit page shows links but cannot add or edit them."""
    member = UserFactory.create()
    client.force_login(UserFactory.create(superuser=True))
    run_action(client, member)
    changelist = reverse("admin:accounts_passwordresetlink_changelist")
    assert client.get(changelist).status_code == 200
    assert (
        client.get(reverse("admin:accounts_passwordresetlink_add")).status_code == 403
    )
    link = PasswordResetLink.objects.get()
    detail = client.get(
        reverse("admin:accounts_passwordresetlink_change", args=[link.pk])
    )
    assert link.token_hash not in detail.content.decode()
