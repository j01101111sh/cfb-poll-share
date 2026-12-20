"""Primary navigation shown in the base layout's header and mobile drawer."""

import logging
from dataclasses import dataclass

from django.urls import NoReverseMatch, reverse

from core.services import features

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, kw_only=True)
class NavEntry:
    """One configured navigation link, before its URL is resolved."""

    label: str
    url_name: str
    # Name of the feature (core.services.features) that must be on for the link.
    feature: str = ""
    # Shown to active staff only.
    staff_only: bool = False
    # Leaves the htmx-boosted site, such as the Django admin.
    external: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class NavItem:
    """One resolved navigation link, ready for a template."""

    label: str
    url: str
    current: bool
    external: bool = False


# The site's top-level sections, in display order. A section whose page has
# not landed yet has no URL to reverse and is left out of the menu, so pages
# only need to use these URL names for their links to appear.
PRIMARY_NAV: tuple[NavEntry, ...] = (
    NavEntry(label="Leaderboards", url_name="stats:leaderboards"),
    NavEntry(label="Rankings", url_name="rankings:index"),
    NavEntry(label="Predictions", url_name="predictions:index"),
    NavEntry(label="Forum", url_name="forum:index", feature="forum"),
    NavEntry(label="Operations", url_name="core:ops-dashboard", staff_only=True),
    NavEntry(
        label="Admin site", url_name="admin:index", staff_only=True, external=True
    ),
)


def is_current(url: str, path: str) -> bool:
    """Return whether ``path`` is the page at ``url`` or a page below it.

    ``/`` only matches itself, otherwise it would mark every page current.
    """
    if url == "/":
        return path == "/"
    return path == url or path.startswith(url.rstrip("/") + "/")


def build_nav(
    path: str,
    entries: tuple[NavEntry, ...] = PRIMARY_NAV,
    *,
    is_staff: bool = False,
) -> list[NavItem]:
    """Resolve ``entries`` into links, marking the one that contains ``path``.

    Entries whose URL name does not resolve, whose feature is off, or that are
    for staff when ``is_staff`` is false are skipped.
    """
    items: list[NavItem] = []
    for entry in entries:
        if entry.staff_only and not is_staff:
            continue
        if entry.feature and not features.is_enabled(entry.feature):
            continue
        try:
            url = reverse(entry.url_name)
        except NoReverseMatch:
            logger.debug("Skipping nav entry %s: no URL yet", entry.url_name)
            continue
        items.append(
            NavItem(
                label=entry.label,
                url=url,
                current=is_current(url, path),
                external=entry.external,
            )
        )
    return items
