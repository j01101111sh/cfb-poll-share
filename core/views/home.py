"""The site root."""

from django.views.generic import RedirectView


class HomeView(RedirectView):
    """Send ``/`` to the rankings gallery until a real home page exists.

    Temporary (302) on purpose: sign-in and first-admin setup both land on ``/``,
    so it must resolve. A splash page can replace this view later.
    """

    pattern_name = "rankings:index"
    permanent = False
