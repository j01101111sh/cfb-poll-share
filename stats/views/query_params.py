"""Read a leaderboard's query string into the plain mapping its service takes."""

from django.http import QueryDict

from stats.services.column_picker import PARAM as COLUMNS_PARAM


def flatten_query(query: QueryDict) -> dict[str, str]:
    """Return ``query`` as one string per key.

    Checkboxes send ``cols`` once per box, so those values are joined into the
    comma list the URL form uses. Any other repeated key keeps its last value.
    """
    flat: dict[str, str] = {key: str(query[key]) for key in query}
    if COLUMNS_PARAM in query:
        flat[COLUMNS_PARAM] = ",".join(query.getlist(COLUMNS_PARAM))
    return flat
