"""Links from a game listed in a table cell to its game page."""

from django.urls import reverse
from django.utils.html import format_html
from django.utils.safestring import SafeString


def game_link(game_id: int, label: str) -> SafeString:
    """Return ``label`` as a link to the page of the game with pk ``game_id``."""
    return format_html(
        '<a href="{}" class="link-tap">{}</a>',
        reverse("stats:game-page", args=[game_id]),
        label,
    )
