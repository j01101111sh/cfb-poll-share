"""Tests for the staff-only UI kit page and its service."""

import pytest
from django.contrib.auth.models import AnonymousUser
from django.http import QueryDict
from django.test import Client
from django.urls import reverse

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.services.ui_kit import PAGE_SIZE, build_samples, can_view_ui_kit
from core.tests.support.layout import squash

URL = "/ui-kit/"


@pytest.mark.django_db
def test_anonymous_is_sent_to_sign_in(client: Client) -> None:
    """Anonymous visitors are redirected to login and return afterwards."""
    response = client.get(URL)
    assert response.status_code == 302
    assert response["Location"] == f"{reverse('accounts:login')}?next={URL}"


@pytest.mark.django_db
def test_regular_user_gets_404(client: Client) -> None:
    """A signed-in user without staff rights gets a 404.

    The page has no owner, so "other user" and "owner" are both this case.
    """
    user = UserFactory.create()
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    assert client.get(URL).status_code == 404


@pytest.mark.django_db
@pytest.mark.usefixtures("recorded_manifest")
@pytest.mark.parametrize("traits", [{"staff": True}, {"superuser": True}])
def test_staff_see_every_partial(client: Client, traits: dict[str, bool]) -> None:
    """Staff and superusers get the page with each partial and a sample toast."""
    user = UserFactory.create(**traits)
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    response = client.get(URL)
    assert response.status_code == 200
    html = squash(response.content.decode())
    for marker in (
        '<form method="get" action="/ui-kit/"',
        "<caption",
        'aria-label="Pagination"',
        "No games yet",
        'id="sample-drawer" popover',
        "This is a sample toast.",
    ):
        assert marker in html


@pytest.mark.django_db
def test_inactive_staff_cannot_view() -> None:
    """An inactive staff account is refused by the access rule."""
    user = UserFactory.create(staff=True, is_active=False)
    assert can_view_ui_kit(user) is False
    assert can_view_ui_kit(AnonymousUser()) is False


def test_samples_paginate() -> None:
    """Rows are split into pages, and a bad page number falls back to page one."""
    first = build_samples(QueryDict(""), "/ui-kit/")
    assert len(first.table.rows) == PAGE_SIZE
    assert first.page.paginator.num_pages == 3
    assert build_samples(QueryDict("page=nope"), "/ui-kit/").page.number == 1
    assert build_samples(QueryDict("page=3"), "/ui-kit/").page.number == 3


def test_samples_filter_by_search_and_conference() -> None:
    """Search matches team names and the conference filter narrows further."""
    samples = build_samples(QueryDict("q=owls&conference=west"), "/ui-kit/")
    names = [row[1].value for row in samples.table.rows]
    assert names == ["Bramble Owls", "Dunmore Owls", "Fairhaven Owls", "Harrow Owls"]


def test_samples_with_no_match_have_an_empty_table() -> None:
    """A search that matches nothing yields a table that shows its empty state."""
    samples = build_samples(QueryDict("q=zzz"), "/ui-kit/")
    assert samples.table.rows == ()
    assert samples.table.empty_title == "No teams match"


def test_samples_nav_marks_ui_kit_current() -> None:
    """The sample menu marks the UI kit as the current page."""
    samples = build_samples(QueryDict(""), "/ui-kit/")
    assert [(item.label, item.current) for item in samples.nav] == [
        ("UI kit", True),
        ("Admin", False),
    ]
