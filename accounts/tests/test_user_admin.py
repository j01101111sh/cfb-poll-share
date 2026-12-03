"""Tests for the user model's admin registration."""

import pytest
from django.contrib import admin
from django.test import Client
from django.urls import reverse

from accounts.admin import UserAdmin
from accounts.models import User
from accounts.tests.factories import UserFactory

pytestmark = pytest.mark.django_db


def test_user_model_is_registered_with_the_project_admin() -> None:
    """``accounts.User`` uses the project's ``UserAdmin``."""
    model_admin = admin.site.get_model_admin(User)  # ty: ignore[missing-attribute]  # django-types lacks this Django 5.0+ method
    assert isinstance(model_admin, UserAdmin)


def test_change_form_shows_membership_fields() -> None:
    """The change form includes the display name and inviter."""
    fields = [
        field for _, options in UserAdmin.fieldsets or () for field in options["fields"]
    ]
    assert "display_name" in fields
    assert "invited_by" in fields


def test_superuser_sees_the_changelist_and_can_search_display_names(
    client: Client,
) -> None:
    """A superuser can list users and find one by display name."""
    UserFactory.create(display_name="Findable Person")
    client.force_login(UserFactory.create(superuser=True))
    response = client.get(reverse("admin:accounts_user_changelist"), {"q": "Findable"})
    assert response.status_code == 200
    assert b"Findable Person" in response.content


def test_superuser_can_open_a_user_change_form(client: Client) -> None:
    """The change form renders, including the inviter field."""
    inviter = UserFactory.create()
    member = UserFactory.create(invited_by=inviter)
    client.force_login(UserFactory.create(superuser=True))
    response = client.get(reverse("admin:accounts_user_change", args=[member.pk]))
    assert response.status_code == 200
    assert b'name="invited_by"' in response.content
    assert b'name="display_name"' in response.content


def test_superuser_can_open_the_add_form(client: Client) -> None:
    """The add form renders with the display name field."""
    client.force_login(UserFactory.create(superuser=True))
    response = client.get(reverse("admin:accounts_user_add"))
    assert response.status_code == 200
    assert b'name="display_name"' in response.content


def test_staff_without_permissions_is_forbidden(client: Client) -> None:
    """Staff need the user permissions before they can manage users."""
    client.force_login(UserFactory.create(staff=True))
    response = client.get(reverse("admin:accounts_user_changelist"))
    assert response.status_code == 403


def test_member_is_sent_to_the_admin_login(client: Client) -> None:
    """A signed-in non-staff member cannot reach the user admin."""
    member = UserFactory.create()
    client.force_login(member)
    response = client.get(reverse("admin:accounts_user_change", args=[member.pk]))
    assert response.status_code == 302
    assert reverse("admin:login") in response["Location"]


def test_anonymous_is_sent_to_the_admin_login(client: Client) -> None:
    """An anonymous visitor is redirected to the admin login."""
    response = client.get(reverse("admin:accounts_user_changelist"))
    assert response.status_code == 302
    assert reverse("admin:login") in response["Location"]
