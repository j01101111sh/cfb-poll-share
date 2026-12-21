"""The admin carries the site's name, theme and links back to the site (#822)."""

import pytest
from django.contrib import admin
from django.contrib.staticfiles import finders
from django.test import Client
from django.urls import reverse
from pytest_django.fixtures import Settings

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD

pytestmark = pytest.mark.django_db


def _staff_client() -> Client:
    """Return a client signed in as a superuser."""
    user = UserFactory.create(superuser=True)
    client = Client()
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def test_admin_titles_come_from_site_name(settings: Settings) -> None:
    """The header and index title are set from ``SITE_NAME`` at startup."""
    assert admin.site.site_header == f"{settings.SITE_NAME} admin"
    assert admin.site.site_title == f"{settings.SITE_NAME} admin"
    assert admin.site.index_title == "Data administration"


def test_admin_index_loads_theme_and_links() -> None:
    """The index links the theme stylesheet and back to the site and ops pages."""
    html = _staff_client().get(reverse("admin:index")).content.decode()
    assert "admin_site/site.css" in html
    assert f'href="{reverse("core:home")}"' in html
    assert f'href="{reverse("core:ops-dashboard")}"' in html


def test_login_page_is_themed_without_staff_links() -> None:
    """The anonymous login page gets the theme but no ops link."""
    html = Client().get(reverse("admin:login")).content.decode()
    assert "admin_site/site.css" in html
    assert reverse("core:ops-dashboard") not in html


def test_theme_stylesheet_is_collected() -> None:
    """The stylesheet exists where the static finders look for it."""
    assert finders.find("admin_site/site.css") is not None
