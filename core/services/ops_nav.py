"""The sub navigation shared by every staff-only operations page."""

import logging
from dataclasses import dataclass

from django.urls import NoReverseMatch, reverse

from core.services import features

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, kw_only=True)
class OpsTab:
    """One configured ops section and the URL names that belong to it."""

    label: str
    url_name: str
    # URL names of this section's pages, so detail pages keep the tab current.
    members: frozenset[str]
    # Name of the feature that must be on for the tab to show.
    feature: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class OpsNavItem:
    """One resolved tab, ready for a template."""

    label: str
    url: str
    current: bool


OPS_TABS: tuple[OpsTab, ...] = (
    OpsTab(
        label="Overview",
        url_name="core:ops-dashboard",
        members=frozenset(
            {"core:ops-dashboard", "core:ops-panel", "core:ops-quota-check"}
        ),
    ),
    OpsTab(
        label="Sync and backfill",
        url_name="core:ops-sync",
        members=frozenset(
            {
                "core:ops-sync",
                "core:ops-sync-running",
                "core:ops-sync-manual",
                "core:ops-sync-backfill",
                "core:ops-sync-run",
                "core:ops-sync-restart",
                "core:ops-sync-call",
                "core:ops-sync-cancel",
            }
        ),
    ),
    OpsTab(
        label="API calls",
        url_name="core:ops-api-calls",
        members=frozenset(
            {"core:ops-api-calls", "core:ops-api-call", "core:ops-api-call-body"}
        ),
    ),
    OpsTab(
        label="Data quality",
        url_name="core:ops-quality-index",
        members=frozenset({"core:ops-quality-index", "core:ops-quality"}),
    ),
    OpsTab(
        label="Webhooks",
        url_name="core:ops-webhooks",
        members=frozenset(
            {
                "core:ops-webhooks",
                "core:ops-webhook-new",
                "core:ops-webhook-edit",
                "core:ops-webhook-delete",
                "core:ops-webhook-test",
            }
        ),
        feature="webhooks",
    ),
)


def build_ops_nav(
    current_url_name: str, tabs: tuple[OpsTab, ...] = OPS_TABS
) -> list[OpsNavItem]:
    """Resolve ``tabs`` into links and mark the one that owns ``current_url_name``.

    Tabs whose feature is off or whose URL name does not resolve are skipped.
    """
    items: list[OpsNavItem] = []
    for tab in tabs:
        if tab.feature and not features.is_enabled(tab.feature):
            continue
        try:
            url = reverse(tab.url_name)
        except NoReverseMatch:
            logger.debug("Skipping ops tab %s: no URL", tab.url_name)
            continue
        items.append(
            OpsNavItem(
                label=tab.label, url=url, current=current_url_name in tab.members
            )
        )
    return items
