"""Download links for a page that can be exported (E11-05)."""

from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlencode

from django.http import QueryDict
from django.urls import reverse

# Query keys that describe the page's position, not its data.
_PAGE_KEYS = frozenset({"page", "excluded_page", "format"})


@dataclass(frozen=True, slots=True)
class ExportLink:
    """One download link: its label and address."""

    label: str
    href: str


def export_links(
    url_name: str, query: QueryDict | Mapping[str, str], *args: object
) -> tuple[ExportLink, ...]:
    """Return CSV and JSON links to ``url_name`` that keep the page's filters.

    Paging parameters are dropped, because an export covers every row.
    """
    base = reverse(url_name, args=args)
    kept = [(k, v) for k, v in query.items() if k not in _PAGE_KEYS and v]
    return tuple(
        ExportLink(
            label=label.upper(), href=f"{base}?{urlencode([*kept, ('format', label)])}"
        )
        for label in ("csv", "json")
    )
