"""Shareable links to a ranking and to one view of it.

The canonical path is ``/r/<slug>/``. It is built from the slug alone, which
never changes, so renaming a ranking never breaks a link. ``?poll=`` and
``?week=`` reproduce which poll and week the sender was looking at.
"""

from urllib.parse import urlencode

from django.conf import settings
from django.urls import reverse

from rankings.models import RankingConfig
from rankings.services.ranking_results import RankingResults


def canonical_path(config: RankingConfig) -> str:
    """Return the ranking's stable path, such as ``/r/abc123/``."""
    return reverse("rankings:detail", kwargs={"slug": config.slug})


def view_query(results: RankingResults) -> str:
    """Return the query string that reproduces ``results``' poll and week.

    The poll is included only when the view is limited to one poll, and the
    week only when a poll release week exists.
    """
    params: dict[str, str] = {}
    if results.selected_poll:
        params["poll"] = results.selected_poll
    if results.selected_week is not None:
        params["week"] = results.selected_week.param
    return urlencode(params)


def permalink_url(config: RankingConfig, results: RankingResults | None = None) -> str:
    """Return the full shareable URL, built from ``APP_BASE_URL``.

    With ``results`` the URL carries the poll and week being viewed.
    """
    url = str(settings.APP_BASE_URL).rstrip("/") + canonical_path(config)
    query = view_query(results) if results is not None else ""
    return f"{url}?{query}" if query else url
