"""Tests for the sub navigation shared by the ops pages."""

import pytest
from django.core.cache import caches
from django.test import Client
from django.urls import reverse

from accounts.tests.factories import UserFactory
from accounts.tests.factories.user import DEFAULT_PASSWORD
from core.services import features
from core.services.ops_nav import OPS_TABS, build_ops_nav
from core.tests.factories import SiteSettingFactory
from core.tests.support.layout import squash
from core.urls import urlpatterns

pytestmark = pytest.mark.django_db


def _staff(client: Client) -> Client:
    """Sign ``client`` in as staff and return it."""
    user = UserFactory.create(staff=True)
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    return client


def _current(url_name: str) -> list[str]:
    """Return the labels of the tabs marked current for ``url_name``."""
    return [i.label for i in build_ops_nav(url_name) if i.current]


def test_every_tab_links_and_detail_pages_keep_their_parent() -> None:
    """Each tab resolves, and a detail page marks exactly its own section."""
    assert [i.label for i in build_ops_nav("")] == [t.label for t in OPS_TABS]
    assert _current("core:ops-dashboard") == ["Overview"]
    assert _current("core:ops-sync-run") == ["Sync and backfill"]
    assert _current("core:ops-api-call") == ["API calls"]
    assert _current("core:ops-quality") == ["Data quality"]
    assert _current("core:ops-webhook-edit") == ["Webhooks"]
    assert _current("core:home") == []


def test_every_ops_url_name_belongs_to_one_tab() -> None:
    """A new ops URL must be added to a tab, or it would show no tab as current.

    Only routes declared directly under ``ops/`` in core.urls are checked.
    """
    ops_names = {
        f"core:{p.name}"
        for p in urlpatterns
        if str(p.pattern).startswith("ops/") and p.name is not None
    }
    owned = [name for tab in OPS_TABS for name in tab.members]
    assert sorted(owned) == sorted(set(owned))
    assert ops_names == set(owned)


def test_webhooks_tab_hides_when_the_feature_is_off() -> None:
    """Switching webhooks off removes the tab."""
    assert "Webhooks" in [i.label for i in build_ops_nav("")]
    SiteSettingFactory.create(
        key=features.FEATURES_BY_NAME["webhooks"].setting_key, value="false"
    )
    caches["default"].clear()
    assert "Webhooks" not in [i.label for i in build_ops_nav("")]


@pytest.mark.usefixtures("recorded_manifest")
@pytest.mark.parametrize(
    ("url_name", "label"),
    [
        ("core:ops-dashboard", "Overview"),
        ("core:ops-sync", "Sync and backfill"),
        ("core:ops-api-calls", "API calls"),
        ("core:ops-quality-index", "Data quality"),
        ("core:ops-webhooks", "Webhooks"),
    ],
)
def test_page_shows_the_nav_with_its_tab_current(
    client: Client, url_name: str, label: str
) -> None:
    """Each tab's page renders the nav and marks only its own tab current."""
    response = _staff(client).get(reverse(url_name))
    assert response.status_code == 200
    html = squash(response.content.decode())
    assert 'aria-label="Operations sections"' in html
    assert f'aria-current="page">{label}</a>' in html


@pytest.mark.usefixtures("recorded_manifest")
def test_non_staff_cannot_open_the_quality_tab(client: Client) -> None:
    """The new Data quality page is staff only like the rest."""
    user = UserFactory.create()
    client.login(username=user.username, password=DEFAULT_PASSWORD)
    assert client.get(reverse("core:ops-quality-index")).status_code == 404


def test_anonymous_visitor_is_sent_to_sign_in(client: Client) -> None:
    """An anonymous visitor gets the same redirect as the other ops pages."""
    response = client.get(reverse("core:ops-quality-index"))
    assert response.status_code == 302
    assert "/accounts/login/" in response["Location"]
