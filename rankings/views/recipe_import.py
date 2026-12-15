"""Create a ranking from a recipe file or pasted JSON."""

import logging
from typing import cast

from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views import View

from accounts.models import User
from rankings.services.recipe_io import (
    MAX_RECIPE_BYTES,
    RecipeImportError,
    import_recipe,
    parse_recipe_text,
)

logger = logging.getLogger(__name__)

TEMPLATE = "rankings/import_recipe.html"


def _posted_text(request: HttpRequest) -> str:
    """Return the uploaded file's text, or the pasted text when no file was sent.

    Raises:
        RecipeImportError: If the file is too large or is not UTF-8 text.
    """
    upload = request.FILES.get("recipe_file")
    if upload is None:
        return str(request.POST.get("recipe_text", ""))
    if upload.size > MAX_RECIPE_BYTES:
        raise RecipeImportError(
            [f"The file is larger than {MAX_RECIPE_BYTES // 1024} KB."]
        )
    try:
        return str(upload.read(MAX_RECIPE_BYTES + 1).decode("utf-8-sig"))
    except UnicodeDecodeError:
        raise RecipeImportError(["The file is not UTF-8 text."]) from None


class RecipeImportView(LoginRequiredMixin, View):
    """Show the import form, and on POST create a ranking owned by the member.

    The ranking starts link-only, like a fork. Any signed-in member may import:
    the result is a new ranking of their own and reads only warehouse stats.
    """

    def get(self, request: HttpRequest) -> HttpResponse:
        """Show the empty form."""
        return render(request, TEMPLATE, {"max_kb": MAX_RECIPE_BYTES // 1024})

    def post(self, request: HttpRequest) -> HttpResponse:
        """Validate the recipe and redirect to the new ranking, or list problems."""
        try:
            document = parse_recipe_text(_posted_text(request))
            config = import_recipe(cast(User, request.user), document)
        except RecipeImportError as error:
            logger.info("Recipe import refused with %d problems", len(error.problems))
            context = {
                "problems": error.problems,
                "recipe_text": request.POST.get("recipe_text", ""),
                "max_kb": MAX_RECIPE_BYTES // 1024,
            }
            return render(request, TEMPLATE, context, status=400)
        return HttpResponseRedirect(reverse("rankings:detail", args=[config.slug]))
