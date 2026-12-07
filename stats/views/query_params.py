"""Read a leaderboard's query string into the plain mapping its service takes."""

from django.http import QueryDict

from stats.services.column_picker import ORDER_PARAM, apply_order
from stats.services.column_picker import PARAM as COLUMNS_PARAM


def flatten_query(query: QueryDict) -> dict[str, str]:
    """Return ``query`` as one string per key.

    Checkboxes send ``cols`` once per box, so those values are joined into the
    comma list the URL form uses, arranged by ``order`` when the form sent one
    (which then disappears, so the address holds one ordered ``cols``). Any
    other repeated key keeps its last value.
    """
    flat: dict[str, str] = {key: query[key] for key in query}
    flat.pop(ORDER_PARAM, None)
    if COLUMNS_PARAM in query:
        joined = ",".join(query.getlist(COLUMNS_PARAM))
        flat[COLUMNS_PARAM] = apply_order(joined, query.get(ORDER_PARAM, ""))
    return flat
