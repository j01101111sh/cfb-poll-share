"""Download of a ranking's recipe as a JSON file."""

from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404
from django.utils.text import slugify
from django.views import View

from rankings.models import RankingConfig
from rankings.services.access import require_view
from rankings.services.recipe_io import RecipeNotSupportedError, recipe_json


class RankingRecipeView(View):
    """Send the recipe of a ranking the viewer may open, as ``recipe.json``.

    Anyone who may open the ranking may download its recipe (it is what the
    page already shows). An unknown slug or a ranking with no recipe answers
    404; one the viewer may not open answers 403.
    """

    http_method_names = ["get"]  # noqa: RUF012  # Django declares this as a plain list

    def get(self, request: HttpRequest, slug: str) -> HttpResponse:
        """Return the recipe file for ``slug``."""
        config = get_object_or_404(RankingConfig, slug=slug)
        require_view(request.user, config)
        try:
            body = recipe_json(config)
        except RecipeNotSupportedError:
            raise Http404 from None
        name = slugify(config.title) or config.slug
        response = HttpResponse(body, content_type="application/json")
        response["Content-Disposition"] = f'attachment; filename="{name}.recipe.json"'
        return response
