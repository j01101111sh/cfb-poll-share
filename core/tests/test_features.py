"""Tests for the ``FEATURE_*`` toggles: URL gate, template tag, nav and services."""

from collections.abc import Generator
from unittest import mock

import pytest
from django.core.cache import caches
from django.template import Context, Template
from django.template.loader import render_to_string
from django.test import Client
from django.urls import reverse

from accounts.models import DeliveryStatus, Notification, NotificationKind, WebhookEvent
from accounts.services import notifications, webhooks
from accounts.tests.factories import UserFactory, WebhookDeliveryFactory
from config.runtime_settings import RUNTIME_SETTINGS
from core.services import features
from core.services.features import UnknownFeatureError
from core.services.navigation import PRIMARY_NAV, build_nav
from core.tests.factories import SiteSettingFactory

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def layout_manifest(recorded_manifest: None) -> None:
    """Let every page render without ``npm run build``."""


@pytest.fixture(autouse=True)
def clean_state(monkeypatch: pytest.MonkeyPatch) -> Generator[None]:
    """Start each test with no runtime environment variables and an empty cache."""
    for setting in RUNTIME_SETTINGS:
        monkeypatch.delenv(setting.key, raising=False)
    caches["default"].clear()
    yield
    caches["default"].clear()


def render_partial(name: str, **context: object) -> str:
    """Render a template partial with ``context``."""
    return render_to_string(name, context)


def switch_off(name: str) -> None:
    """Save a database value that turns the feature off."""
    SiteSettingFactory.create(
        key=features.FEATURES_BY_NAME[name].setting_key, value="false"
    )
    caches["default"].clear()


# Opt-in features: they spend CFBD quota, so they start switched off.
OFF_BY_DEFAULT = {"game_efficiency", "player_stats"}


def test_every_feature_has_a_bool_setting() -> None:
    """Each feature points at a registered boolean setting.

    It defaults on, except the opt-in features that spend CFBD quota.
    """
    by_key = {s.key: s for s in RUNTIME_SETTINGS}
    for feature in features.FEATURES:
        setting = by_key[feature.setting_key]
        assert setting.kind == "bool"
        assert setting.default is (feature.name not in OFF_BY_DEFAULT)


def test_features_default_on_except_webhooks_for_public() -> None:
    """Everything is on by default but the opt-in features; webhooks are off for public."""
    assert all(
        features.is_enabled(f.name)
        for f in features.FEATURES
        if f.name not in OFF_BY_DEFAULT
    )
    assert not features.is_enabled("game_efficiency")
    SiteSettingFactory.create(key="INSTANCE_PROFILE", value="public")
    caches["default"].clear()
    assert not features.is_enabled("webhooks")
    assert features.is_enabled("forum")


def test_env_overrides_the_admin_value(monkeypatch: pytest.MonkeyPatch) -> None:
    """The environment variable wins over a saved value."""
    switch_off("forum")
    monkeypatch.setenv("FEATURE_FORUM", "true")
    assert features.is_enabled("forum")


def test_unknown_feature_raises() -> None:
    """Asking about a name that is not a feature is an error, not 'off'."""
    with pytest.raises(UnknownFeatureError):
        features.is_enabled("nope")


def test_forum_urls_return_404_when_off(client: Client) -> None:
    """The whole forum namespace disappears, and comes back when switched on."""
    url = reverse("forum:index")
    assert client.get(url).status_code != 404
    switch_off("forum")
    assert client.get(url).status_code == 404
    assert client.get(reverse("forum:search")).status_code == 404


def test_other_pages_stay_up_when_a_feature_is_off(client: Client) -> None:
    """Switching the forum off does not touch leaderboards."""
    switch_off("forum")
    assert client.get(reverse("stats:leaderboards")).status_code == 200


@pytest.mark.parametrize(
    ("name", "url_name"),
    [
        ("notifications", "accounts:notifications"),
        ("notifications", "accounts:notification-settings"),
        ("webhooks", "core:ops-webhooks"),
        ("webhooks", "core:ops-webhook-new"),
    ],
)
def test_staff_and_member_pages_404_when_off(
    client: Client, name: str, url_name: str
) -> None:
    """Gated pages 404 even for a signed-in staff member."""
    user = UserFactory.create(is_staff=True, is_superuser=True)
    client.force_login(user)
    assert client.get(reverse(url_name)).status_code != 404
    switch_off(name)
    assert client.get(reverse(url_name)).status_code == 404


@pytest.mark.parametrize(
    ("name", "url_name", "kwargs"),
    [
        ("exports", "rankings:export", {"slug": "x"}),
        ("exports", "rankings:reddit", {"slug": "x"}),
        ("exports", "stats:leaderboard-export", {}),
        ("share_images", "rankings:image", {"slug": "x"}),
        ("share_images", "predictions:model-image", {"slug": "x"}),
        ("model_comments", "predictions:comment-post", {"slug": "x"}),
    ],
)
def test_gated_urls_404_even_for_unknown_objects(
    client: Client, name: str, url_name: str, kwargs: dict[str, str]
) -> None:
    """The gate runs before the view, so an off feature never looks up objects."""
    client.force_login(UserFactory.create())
    switch_off(name)
    assert client.get(reverse(url_name, kwargs=kwargs)).status_code == 404
    assert client.post(reverse(url_name, kwargs=kwargs)).status_code == 404


def test_feature_tag_follows_the_setting() -> None:
    """``{% feature %}`` renders on or off with the setting."""
    template = Template('{% load features %}{% feature "forum" as on %}{{ on }}')
    assert template.render(Context()) == "True"
    switch_off("forum")
    assert template.render(Context()) == "False"


def test_nav_hides_the_forum_when_off() -> None:
    """The Forum link leaves the primary navigation and returns when on."""
    assert "Forum" in [i.label for i in build_nav("/", PRIMARY_NAV)]
    switch_off("forum")
    assert "Forum" not in [i.label for i in build_nav("/", PRIMARY_NAV)]


def test_bell_and_drawer_link_hide_when_notifications_off(client: Client) -> None:
    """A signed-in member sees no bell or inbox link while notifications are off."""
    client.force_login(UserFactory.create())
    on = client.get(reverse("stats:leaderboards")).content.decode()
    assert 'aria-label="Notifications' in on
    switch_off("notifications")
    off = client.get(reverse("stats:leaderboards")).content.decode()
    assert 'aria-label="Notifications' not in off
    assert reverse("accounts:notifications") not in off


def test_notify_stores_nothing_when_off() -> None:
    """No notification is stored while the feature is off, and one is when on."""
    user = UserFactory.create()
    kind = NotificationKind.MODEL_GRADED
    assert notifications.notify(user, kind, title="on") is not None
    switch_off("notifications")
    assert notifications.notify(user, kind, title="off") is None
    assert Notification.objects.filter(recipient=user).count() == 1


def test_dispatch_queues_nothing_when_webhooks_off() -> None:
    """With webhooks off, nothing is queued and no request is sent."""
    switch_off("webhooks")
    with mock.patch.object(webhooks, "_enqueue") as enqueue:
        assert webhooks.dispatch(WebhookEvent.SYNC_FAILED, title="t") == 0
    enqueue.assert_not_called()
    assert webhooks.retry_due() == 0


def test_export_links_hide_when_exports_off() -> None:
    """The download panel renders nothing while exports are off."""
    link = mock.Mock(href="/x/", label="CSV")
    request = mock.Mock()
    request.user.is_authenticated = True
    html = render_partial(
        "ui/export_links.html#export_links", links=(link,), request=request
    )
    assert "Download" in html
    switch_off("exports")
    assert "Download" not in render_partial(
        "ui/export_links.html#export_links", links=(link,), request=request
    )


def test_share_panel_hides_when_images_off() -> None:
    """The share image panel renders nothing while share images are off."""
    html = render_partial("ui/share_image.html#share_image", src="/i/", alt="a")
    assert "Download SVG" in html
    switch_off("share_images")
    assert (
        render_partial("ui/share_image.html#share_image", src="/i/", alt="a").strip()
        == ""
    )


def test_pending_delivery_is_not_sent_while_webhooks_off() -> None:
    """An already queued delivery stays untouched when webhooks are off."""
    delivery = WebhookDeliveryFactory.create()
    switch_off("webhooks")
    assert webhooks.attempt(delivery) is False
    delivery.refresh_from_db()
    assert delivery.attempts == 0
    assert delivery.status == DeliveryStatus.PENDING


@pytest.mark.parametrize(
    ("name", "url_name", "kwargs"),
    [
        ("backtest", "predictions:backtest-start", {"slug": "x"}),
        ("backtest", "predictions:backtest", {"slug": "x", "run_id": "r"}),
        ("backtest", "predictions:draft-backtest-start", {}),
        ("backtest", "predictions:draft-backtest", {"run_id": "r"}),
        ("simulation", "predictions:simulate", {"slug": "x"}),
        ("group_poll", "rankings:group_poll", {}),
        ("group_poll", "rankings:group_poll_post", {}),
        ("brackets", "predictions:brackets", {}),
        ("brackets", "predictions:bracket", {"slug": "x"}),
        ("ranking_manual", "rankings:new_manual", {}),
        ("ranking_points", "rankings:new_points", {}),
        ("ranking_formula", "rankings:new_formula", {}),
        ("ranking_stages", "rankings:new_stages", {}),
        ("ranking_consensus", "rankings:new_consensus", {}),
        ("ranking_adjusted", "rankings:adjust_start", {"slug": "x"}),
    ],
)
def test_batch_two_urls_404_when_off(
    client: Client, name: str, url_name: str, kwargs: dict[str, str]
) -> None:
    """Each remaining feature and ranking type hides its URLs when off."""
    client.force_login(UserFactory.create())
    switch_off(name)
    url = reverse(url_name, kwargs=kwargs)
    assert client.get(url).status_code == 404
    assert client.post(url).status_code == 404


def test_new_ranking_types_open_by_default(client: Client) -> None:
    """With nothing switched off, the create pages are reachable."""
    client.force_login(UserFactory.create())
    for url_name in (
        "rankings:new_manual",
        "rankings:new_points",
        "rankings:new_formula",
    ):
        assert client.get(reverse(url_name)).status_code == 200


def test_gallery_links_follow_the_ranking_type_toggles(client: Client) -> None:
    """The gallery drops the link for a type that is off and keeps the others."""
    client.force_login(UserFactory.create())
    manual, points = reverse("rankings:new_manual"), reverse("rankings:new_points")
    html = client.get(reverse("rankings:index")).content.decode()
    assert manual in html
    assert points in html
    switch_off("ranking_manual")
    html = client.get(reverse("rankings:index")).content.decode()
    assert manual not in html
    assert points in html


def test_gallery_hides_group_poll_when_off(client: Client) -> None:
    """The Group Poll link leaves the gallery with the feature."""
    client.force_login(UserFactory.create())
    link = reverse("rankings:group_poll")
    assert link in client.get(reverse("rankings:index")).content.decode()
    switch_off("group_poll")
    assert link not in client.get(reverse("rankings:index")).content.decode()


def test_predictive_leaderboard_hides_brackets_link_when_off(client: Client) -> None:
    """The brackets link leaves the predictive leaderboard when brackets are off."""
    client.force_login(UserFactory.create())
    link = reverse("predictions:brackets")
    assert link in client.get(reverse("predictions:index")).content.decode()
    switch_off("brackets")
    assert link not in client.get(reverse("predictions:index")).content.decode()


def test_backtest_and_simulation_default_off_for_public() -> None:
    """Heavy on-request work is off by default on the public profile only."""
    assert features.is_enabled("backtest")
    SiteSettingFactory.create(key="INSTANCE_PROFILE", value="public")
    caches["default"].clear()
    assert not features.is_enabled("backtest")
    assert not features.is_enabled("simulation")
    assert features.is_enabled("brackets")


def test_builder_hides_the_draft_backtest_when_backtests_are_off(
    client: Client,
) -> None:
    """The builder offers the try-before-save backtest only while backtests are on."""
    client.force_login(UserFactory.create())
    url = reverse("rankings:new")
    assert (
        reverse("predictions:draft-backtest-start") in client.get(url).content.decode()
    )
    switch_off("backtest")
    assert (
        reverse("predictions:draft-backtest-start")
        not in client.get(url).content.decode()
    )
