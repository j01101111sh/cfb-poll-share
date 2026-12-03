"""Tests for deleting your own account."""

import pytest
from django.test import Client
from django.urls import reverse

from accounts.models import User
from accounts.services.account_deletion import AccountDeletionError, delete_account
from accounts.services.member_names import FORMER_MEMBER_NAME, member_name
from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from accounts.tests.passwords import new_password

pytestmark = pytest.mark.django_db

URL = reverse("accounts:delete-account")


def test_anonymous_is_sent_to_sign_in(client: Client) -> None:
    """Signed-out visitors cannot reach the page."""
    assert client.get(URL).status_code == 302
    assert client.post(URL, {"password": DEFAULT_PASSWORD}).status_code == 302


def test_page_renders_for_a_member(client: Client) -> None:
    """The confirmation page explains what happens."""
    client.force_login(UserFactory.create())
    response = client.get(URL)
    assert response.status_code == 200
    assert "Former member" in response.content.decode()


def test_correct_password_deletes_and_signs_out(client: Client) -> None:
    """The user row is gone and the session no longer works."""
    user = UserFactory.create()
    client.force_login(user)
    response = client.post(URL, {"password": DEFAULT_PASSWORD})
    assert response.status_code == 302
    assert response["Location"] == reverse("accounts:login")
    assert not User.objects.filter(pk=user.pk).exists()
    assert client.get(reverse("accounts:profile")).status_code == 302


def test_wrong_password_keeps_the_account(client: Client) -> None:
    """A bad password shows an error and deletes nothing."""
    user = UserFactory.create()
    client.force_login(user)
    response = client.post(URL, {"password": new_password()})
    assert response.status_code == 200
    assert 'role="alert"' in response.content.decode()
    assert User.objects.filter(pk=user.pk).exists()


def test_deleting_keeps_invited_accounts() -> None:
    """Accounts the user invited survive with no inviter."""
    inviter = UserFactory.create()
    invitee = UserFactory.create(invited_by=inviter)
    delete_account(inviter)
    invitee.refresh_from_db()
    assert invitee.invited_by is None


def test_other_users_are_untouched() -> None:
    """Only the one account is removed."""
    user, other = UserFactory.create(), UserFactory.create()
    delete_account(user)
    assert User.objects.filter(pk=other.pk).exists()


def test_last_superuser_cannot_be_deleted(client: Client) -> None:
    """The only active superuser is refused, with a message."""
    admin = UserFactory.create(superuser=True)
    client.force_login(admin)
    response = client.post(URL, {"password": DEFAULT_PASSWORD})
    assert response.status_code == 200
    assert "only administrator" in response.content.decode()
    assert User.objects.filter(pk=admin.pk).exists()
    with pytest.raises(AccountDeletionError):
        delete_account(admin)


def test_a_superuser_can_be_deleted_when_another_exists() -> None:
    """With a second active superuser the deletion goes through."""
    admin = UserFactory.create(superuser=True)
    UserFactory.create(superuser=True)
    delete_account(admin)
    assert not User.objects.filter(pk=admin.pk).exists()


def test_member_name_shows_former_member_for_none() -> None:
    """Rows whose owner is gone are labelled, never hidden."""
    assert member_name(None) == FORMER_MEMBER_NAME == "Former member"
    assert member_name(UserFactory.create(display_name="Ada")) == "Ada"
