"""Human-assisted rankings: start one from an existing ranking, then adjust it."""

import logging
from typing import Any, cast

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ValidationError
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views import View

from accounts.models import User
from rankings.models import RankingConfig
from rankings.services.access import require_edit, require_view
from rankings.services.adjusted import (
    AdjustRow,
    adjust_errors,
    create_adjusted,
    move_adjusted,
    parse_adjust_rows,
    save_adjusted,
    stored_rows,
)

logger = logging.getLogger(__name__)

TEMPLATE = "rankings/adjust.html"


def _get_ranking(slug: str) -> RankingConfig:
    """Return the ranking named ``slug`` or raise 404."""
    try:
        return RankingConfig.objects.select_related("adjusted_from").get(slug=slug)
    except RankingConfig.DoesNotExist:
        raise Http404 from None


class StartAdjustedView(LoginRequiredMixin, View):
    """POST: copy a ranking you may view into an adjustable copy you own."""

    def post(self, request: HttpRequest, slug: str) -> HttpResponse:
        """Create the copy and open it, or go back with the reason it failed."""
        base = _get_ranking(slug)
        require_view(request.user, base)
        try:
            config = create_adjusted(
                cast(User, request.user), base, request.POST.get("week", "")
            )
        except ValidationError as error:
            logger.info("Could not adjust ranking %s: %s", base.pk, error.messages)
            return render(
                request,
                "rankings/adjust_failed.html",
                {"config": base, "reason": " ".join(error.messages)},
                status=422,
            )
        return HttpResponseRedirect(reverse("rankings:adjust", args=[config.slug]))


class AdjustRankingView(LoginRequiredMixin, View):
    """Move teams, pin them and add notes in an adjusted ranking you own.

    A POST does one thing: move a team, toggle a pin (both just draw the page
    again, so they work without JavaScript), or save. Only the owner may edit.
    """

    def _config(self, slug: str, request: HttpRequest) -> RankingConfig:
        """Return the adjusted ranking, 403 for non-owners, 404 if not adjusted."""
        config = _get_ranking(slug)
        require_edit(request.user, config)
        if not config.is_adjusted:
            raise Http404
        return config

    def _page(
        self,
        request: HttpRequest,
        config: RankingConfig,
        rows: list[AdjustRow],
        max_move: str,
        errors: list[str] | None = None,
    ) -> HttpResponse:
        """Draw the page with the current order."""
        context: dict[str, Any] = {
            "config": config,
            "rows": rows,
            "errors": errors or [],
            "max_move": max_move,
        }
        return render(request, TEMPLATE, context)

    def get(self, request: HttpRequest, slug: str) -> HttpResponse:
        """Show the saved order."""
        config = self._config(slug, request)
        return self._page(
            request,
            config,
            stored_rows(config),
            "" if config.max_move is None else str(config.max_move),
        )

    def post(self, request: HttpRequest, slug: str) -> HttpResponse:
        """Move a team, toggle a pin, or save."""
        config = self._config(slug, request)
        post = request.POST
        rows = parse_adjust_rows(
            config, post.getlist("team"), post.getlist("note"), post.getlist("pinned")
        )
        raw_limit = post.get("max_move", "").strip()
        if moved := post.get("move_up", ""):
            return self._page(
                request, config, move_adjusted(rows, moved, "up"), raw_limit
            )
        if moved := post.get("move_down", ""):
            return self._page(
                request, config, move_adjusted(rows, moved, "down"), raw_limit
            )
        if toggled := post.get("toggle_pin", ""):
            for row in rows:
                if str(row.team.pk) == toggled:
                    row.pinned = not row.pinned
            return self._page(request, config, rows, raw_limit)
        if raw_limit and not (raw_limit.isdigit() and int(raw_limit) >= 1):
            return self._page(
                request, config, rows, raw_limit, ["The move limit must be 1 or more."]
            )
        limit = int(raw_limit) if raw_limit else None
        errors = adjust_errors(config, rows, limit)
        if errors:
            return self._page(request, config, rows, raw_limit, errors)
        saved = save_adjusted(config, cast(User, request.user), rows, limit)
        return HttpResponseRedirect(reverse("rankings:detail", args=[saved.slug]))
