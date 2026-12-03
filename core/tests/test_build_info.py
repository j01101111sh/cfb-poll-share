"""Tests for showing the running version and commit."""

import pytest
from django.test import Client, RequestFactory
from django.urls import reverse
from pytest_django.fixtures import Settings

from accounts.tests.factories import UserFactory
from core.context_processors.build import build
from core.services.build_info import BuildInfo, get_build_info
from core.tests.support.layout import squash

COMMIT = "0ff8ff8a1b2c3d4e5f60718293a4b5c6d7e8f901"


def test_label_shows_version_and_short_commit() -> None:
    """The label joins the version and the first seven commit characters."""
    assert BuildInfo(version="1.2.3", commit=COMMIT).label == "1.2.3 (0ff8ff8)"


def test_label_without_commit_is_just_the_version() -> None:
    """A build with no commit shows only the version."""
    assert BuildInfo(version="dev", commit="").label == "dev"


def test_get_build_info_reads_settings(settings: Settings) -> None:
    """The version and commit come from ``APP_VERSION`` and ``APP_COMMIT``."""
    settings.APP_VERSION = "edge"
    settings.APP_COMMIT = COMMIT
    assert get_build_info() == BuildInfo(version="edge", commit=COMMIT)


def test_context_processor_exposes_build_info(
    rf: RequestFactory, settings: Settings
) -> None:
    """Templates receive ``build_info``."""
    settings.APP_VERSION = "1.0.0"
    settings.APP_COMMIT = COMMIT
    assert build(rf.get("/"))["build_info"].version == "1.0.0"


@pytest.mark.usefixtures("recorded_manifest")
@pytest.mark.django_db
def test_footer_shows_version_and_commit(client: Client, settings: Settings) -> None:
    """Every page that extends the base layout shows the build in its footer."""
    settings.APP_VERSION = "1.2.3"
    settings.APP_COMMIT = COMMIT
    client.force_login(UserFactory.create(staff=True))
    html = squash(client.get("/ui-kit/").content.decode())
    footer = html.split("<footer", 1)[1]
    assert "Version 1.2.3 (0ff8ff8)" in footer


@pytest.mark.django_db
def test_admin_footer_shows_version_and_commit(
    client: Client, settings: Settings
) -> None:
    """The admin pages show the build too."""
    settings.APP_VERSION = "1.2.3"
    settings.APP_COMMIT = COMMIT
    client.force_login(UserFactory.create(superuser=True))
    html = squash(client.get(reverse("admin:index")).content.decode())
    footer = html.split('<footer id="footer"', 1)[1]
    assert "Version 1.2.3 (0ff8ff8)" in footer


@pytest.mark.django_db
def test_admin_login_page_renders_with_footer_override(client: Client) -> None:
    """The login page still renders with the footer override in place."""
    assert client.get(reverse("admin:login")).status_code == 200
