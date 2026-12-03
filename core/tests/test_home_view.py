"""Tests for the public home page."""

import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.test import Client, override_settings
from django.urls import reverse

from core.services.home_content import DESCRIPTION, FEATURES, STEPS

FIXTURE = Path(__file__).parent / "fixtures" / "frontend_manifest.json"


@pytest.fixture(autouse=True)
def recorded_manifest() -> Iterator[None]:
    """Point the frontend tags at the recorded manifest, so no build is needed."""
    with override_settings(FRONTEND_MANIFEST_PATH=FIXTURE):
        yield


def get_home(client: Client) -> str:
    """Request the home page, assert it succeeded, and return its HTML."""
    response = client.get(reverse("core:home"))
    assert response.status_code == 200
    return response.content.decode()


def test_home_is_the_site_root() -> None:
    """The home page is served at ``/``."""
    assert reverse("core:home") == "/"


def test_home_uses_home_template(client: Client) -> None:
    """The view renders ``core/home.html`` on top of the base layout."""
    response = client.get("/")
    assert [t.name for t in response.templates][:2] == [
        "core/home.html",
        "core/base.html",
    ]


@pytest.mark.django_db
def test_anonymous_visitor_sees_home(client: Client) -> None:
    """Anyone can read the home page without signing in."""
    assert "What you can do" in get_home(client)


@pytest.mark.django_db
def test_signed_in_user_sees_home(client: Client) -> None:
    """A signed-in user who owns nothing gets the same page."""
    user = User.objects.create_user(username="owner")
    client.force_login(user)
    assert "What you can do" in get_home(client)


@pytest.mark.django_db
def test_other_user_sees_home(client: Client) -> None:
    """A second, unrelated user gets the same page; nothing on it is per-user."""
    User.objects.create_user(username="owner")
    other = User.objects.create_user(username="other")
    client.force_login(other)
    assert "What you can do" in get_home(client)


@pytest.mark.django_db
def test_staff_user_sees_home(admin_client: Client) -> None:
    """Staff get the same public page."""
    assert "What you can do" in get_home(admin_client)


@override_settings(SITE_NAME="Saturday Lab")
def test_site_name_comes_from_setting(client: Client) -> None:
    """The title, header and copy use ``SITE_NAME``, not a hard-coded name."""
    html = get_home(client)
    title = re.search(r"<title>(.*?)</title>", html, flags=re.S)
    assert title is not None
    assert title.group(1).split()[:2] == ["Saturday", "Lab:"]
    assert html.count("Saturday Lab") >= 3
    assert "CFBD Ranker" not in html


def test_home_lists_every_feature_and_step(client: Client) -> None:
    """Each feature card and each step of "How it works" is on the page."""
    html = get_home(client)
    for feature in FEATURES:
        assert f'id="feature-{feature.slug}"' in html
        assert feature.title in html
    for step in STEPS:
        assert step.title in html


def test_unbuilt_sections_show_coming_soon(client: Client) -> None:
    """Sections without a page yet show a badge instead of a dead link."""
    html = get_home(client)
    unbuilt = [f for f in FEATURES if f.url_name is None]
    assert html.count("Coming soon") == len(unbuilt)


def test_home_has_landmarks_and_skip_link(client: Client) -> None:
    """The page has a skip link to ``main`` and one ``h1``."""
    html = get_home(client)
    assert '<a href="#main"' in html
    assert '<main id="main">' in html
    assert len(re.findall(r"<h1\b", html)) == 1


def test_home_has_no_inline_script_or_style(client: Client) -> None:
    """No inline script bodies, style blocks or style attributes, for the strict CSP."""
    html = get_home(client)
    scripts = re.findall(r"<script\b([^>]*)>(.*?)</script>", html, flags=re.S)
    assert scripts
    assert all('src="' in attrs and body.strip() == "" for attrs, body in scripts)
    assert "<style" not in html
    assert not re.search(r"\sstyle=", html)
    assert not re.search(r"\son[a-z]+=", html)


def test_home_has_meta_description(client: Client) -> None:
    """The page describes itself for search results and link previews."""
    pattern = rf'name="description"\s+content="{re.escape(DESCRIPTION)}"'
    assert re.search(pattern, get_home(client))
