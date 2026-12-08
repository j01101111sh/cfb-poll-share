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


# Link text for formats whose name is not just the upper-cased extension.
_LABELS = {"xlsx": "Excel"}


def export_links(
    url_name: str,
    query: QueryDict | Mapping[str, str],
    *args: object,
    formats: tuple[str, ...] = ("csv", "json"),
) -> tuple[ExportLink, ...]:
    """Return links to ``url_name`` in each of ``formats``, keeping the filters.

    Paging parameters are dropped, because an export covers every row.
    """
    base = reverse(url_name, args=args)
    kept = [(k, v) for k, v in query.items() if k not in _PAGE_KEYS and v]
    return tuple(
        ExportLink(
            label=_LABELS.get(fmt, fmt.upper()),
            href=f"{base}?{urlencode([*kept, ('format', fmt)])}",
        )
        for fmt in formats
    )
