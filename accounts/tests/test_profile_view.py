"""Tests for the profile settings page."""

import pytest
from django.test import Client
from django.urls import reverse

from accounts.models import User
from accounts.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

URL = reverse("accounts:profile")


def test_anonymous_is_sent_to_sign_in(client: Client) -> None:
    """Signed-out visitors are redirected to the login page with ``next``."""
    response = client.get(URL)
    assert response.status_code == 302
    assert response["Location"] == f"{reverse('accounts:login')}?next={URL}"


@pytest.mark.parametrize("staff", [False, True])
def test_member_and_staff_see_their_own_form(client: Client, staff: bool) -> None:
    """The form is prefilled from the signed-in user."""
    user = UserFactory.create(staff=staff, display_name="Pat Quinn")
    client.force_login(user)
    response = client.get(URL)
    assert response.status_code == 200
    assert 'value="Pat Quinn"' in response.content.decode()


def test_saving_updates_name_and_zone(client: Client) -> None:
    """A valid post changes the display name and time zone."""
    user = UserFactory.create()
    client.force_login(user)
    response = client.post(
        URL, {"display_name": "New Name", "time_zone": "America/Chicago"}
    )
    assert response.status_code == 302
    user.refresh_from_db()
    assert user.display_name == "New Name"
    assert user.time_zone == "America/Chicago"


def test_blank_name_falls_back_to_username(client: Client) -> None:
    """An empty display name is allowed and shows the username."""
    user = UserFactory.create()
    client.force_login(user)
    client.post(URL, {"display_name": "", "time_zone": "UTC"})
    user.refresh_from_db()
    assert user.public_name == user.username


def test_unknown_time_zone_is_rejected(client: Client) -> None:
    """A made-up zone shows an error and changes nothing."""
    user = UserFactory.create(display_name="Keep")
    client.force_login(user)
    response = client.post(URL, {"display_name": "Changed", "time_zone": "Mars/Base"})
    assert response.status_code == 200
    assert 'role="alert"' in response.content.decode()
    user.refresh_from_db()
    assert user.display_name == "Keep"
    assert user.time_zone == ""


def test_time_zone_can_be_cleared_to_follow_the_site(client: Client) -> None:
    """An empty field saves, and the help text names the site zone."""
    user = UserFactory.create(time_zone="Asia/Tokyo")
    client.force_login(user)
    assert "(America/New_York)" in client.get(URL).content.decode()
    response = client.post(URL, {"display_name": "", "time_zone": ""})
    assert response.status_code == 302
    user.refresh_from_db()
    assert user.time_zone == ""


def test_posting_cannot_edit_another_user(client: Client) -> None:
    """Extra fields such as ``id`` or ``is_staff`` are ignored."""
    other = UserFactory.create(display_name="Other")
    user = UserFactory.create()
    client.force_login(user)
    client.post(
        URL,
        {"display_name": "Me", "time_zone": "UTC", "id": other.pk, "is_staff": "on"},
    )
    other.refresh_from_db()
    user.refresh_from_db()
    assert other.display_name == "Other"
    assert user.display_name == "Me"
    assert not user.is_staff


def test_drawer_links_to_the_profile(client: Client) -> None:
    """The account drawer offers the profile page."""
    client.force_login(UserFactory.create())
    response = client.get(URL)
    assert f'href="{URL}"' in response.content.decode()


def test_saving_does_not_touch_other_users_data(client: Client) -> None:
    """Only the signed-in row changes."""
    user = UserFactory.create()
    other = UserFactory.create(time_zone="Asia/Tokyo")
    client.force_login(user)
    client.post(URL, {"display_name": "X", "time_zone": "UTC"})
    assert User.objects.get(pk=other.pk).time_zone == "Asia/Tokyo"


def test_time_zone_field_is_a_searchable_datalist(client: Client) -> None:
    """The zone field is a text input backed by a datalist of every zone."""
    client.force_login(UserFactory.create())
    html = client.get(URL).content.decode()
    assert 'list="time-zone-options"' in html
    assert '<datalist id="time-zone-options">' in html
    assert '<option value="America/Chicago"></option>' in html
    assert "<select" not in html.split('name="time_zone"')[1].split("</div>")[0]
