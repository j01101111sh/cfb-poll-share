"""Tests for the primary navigation service."""

import pytest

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


def test_operations_link_is_the_last_staff_entry() -> None:
    """The primary nav ends with the staff-only Operations link."""
    last = PRIMARY_NAV[-1]
    assert (last.label, last.url_name, last.staff_only) == (
        "Operations",
        "core:ops-dashboard",
        True,
    )
