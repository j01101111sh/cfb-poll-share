"""Tests for the primary navigation service."""

import pytest
from django.urls import reverse

from core.services.navigation import PRIMARY_NAV, NavEntry, build_nav, is_current


@pytest.mark.parametrize(
    ("url", "path", "expected"),
    [
        ("/rankings/", "/rankings/", True),
        ("/rankings/", "/rankings/42/", True),
        ("/rankings/", "/rankings-archive/", False),
        ("/rankings/", "/", False),
        ("/", "/", True),
        ("/", "/rankings/", False),
    ],
)
def test_is_current(url: str, path: str, expected: bool) -> None:
    """A link is current on its own page and pages below it, and ``/`` only on itself."""
    assert is_current(url, path) is expected


def test_build_nav_resolves_and_marks_current() -> None:
    """Entries become links in order, and the one containing the path is current."""
    entries = (
        NavEntry(label="UI kit", url_name="core:ui-kit"),
        NavEntry(label="Admin", url_name="admin:index"),
    )
    items = build_nav("/admin/auth/", entries)
    assert [(item.label, item.url, item.current) for item in items] == [
        ("UI kit", "/ui-kit/", False),
        ("Admin", "/admin/", True),
    ]


def test_build_nav_skips_entries_without_a_url() -> None:
    """An entry whose page has not landed yet is left out instead of failing."""
    entries = (
        NavEntry(label="Missing", url_name="nowhere:index"),
        NavEntry(label="Admin", url_name="admin:index"),
    )
    assert [item.label for item in build_nav("/", entries)] == ["Admin"]


def test_primary_nav_names_each_section_once() -> None:
    """The configured sections have distinct labels and URL names."""
    assert len({entry.label for entry in PRIMARY_NAV}) == len(PRIMARY_NAV)
    assert len({entry.url_name for entry in PRIMARY_NAV}) == len(PRIMARY_NAV)


def test_staff_only_entries_need_staff() -> None:
    """An entry marked staff-only is listed for staff and left out otherwise."""
    entries = (
        NavEntry(label="UI kit", url_name="core:ui-kit"),
        NavEntry(label="Admin", url_name="admin:index", staff_only=True),
    )
    assert [item.label for item in build_nav("/", entries)] == ["UI kit"]
    staff = build_nav("/", entries, is_staff=True)
    assert [item.label for item in staff] == ["UI kit", "Admin"]


def test_operations_link_is_followed_by_the_admin_site_link() -> None:
    """The primary nav ends with the staff-only Operations and Admin site links."""
    operations, admin_site = PRIMARY_NAV[-2:]
    assert (operations.label, operations.url_name, operations.staff_only) == (
        "Operations",
        "core:ops-dashboard",
        True,
    )
    assert (admin_site.label, admin_site.url_name) == ("Admin site", "admin:index")
    assert admin_site.staff_only
    assert admin_site.external


@pytest.mark.django_db
def test_admin_site_link_follows_admin_url_path() -> None:
    """The admin link resolves by URL name, so a custom ADMIN_URL_PATH works."""
    labels = {i.label: i for i in build_nav("/", is_staff=True)}
    assert labels["Admin site"].url == reverse("admin:index")
    assert labels["Admin site"].external
    assert "Admin site" not in {i.label for i in build_nav("/")}
