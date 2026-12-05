"""Send the old ranking path to the canonical ``/r/<slug>/`` link."""

from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import RedirectView


class RankingLegacyRedirectView(LoginRequiredMixin, RedirectView):
    """Permanently redirect ``/rankings/<slug>/`` to ``/r/<slug>/``.

    Links shared before permalinks existed keep working. The query string is
    kept, and sign-in is still required first, like the canonical page.
    """

    permanent = True
    query_string = True
    pattern_name = "rankings:detail"
