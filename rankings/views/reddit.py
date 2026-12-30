"""A ranking's results as a Reddit post: shown for copying, or downloaded."""

from typing import Any, override
from urllib.parse import urlencode

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpRequest, HttpResponse
from django.utils.functional import cached_property
from django.views.generic import TemplateView

from core.services.export_limit import (
    TOO_MANY_EXPORTS,
    ExportRateLimitedError,
    count_export,
)
from core.services.export_stream import as_download, export_filename
from rankings.models import RankingConfig
from rankings.services.access import require_view
from rankings.services.reddit_post import reddit_post


class RankingRedditView(LoginRequiredMixin, TemplateView):
    """Show the Markdown post in a read-only box; ``?download=1`` saves a ``.md``.

    Access matches the ranking page. Only the download counts toward the
    export rate limit: the box shows what the page already shows.
    """

    template_name = "rankings/reddit.html"

    @cached_property
    def _config(self) -> RankingConfig:
        """Return the ranking named in the URL, if the viewer may open it."""
        try:
            config = RankingConfig.objects.get(slug=self.kwargs["slug"])
        except RankingConfig.DoesNotExist:
            raise Http404 from None
        require_view(self.request.user, config)
        return config

    @override
    def get(
        self, request: HttpRequest, *args: object, **kwargs: object
    ) -> HttpResponse:
        """Render the page, or the file when ``download`` is set."""
        config = self._config
        if request.GET.get("download", "") != "":
            return self._download(request, config)
        return super().get(request, *args, **kwargs)

    def _download(self, request: HttpRequest, config: RankingConfig) -> HttpResponse:
        """Return the post as a ``.md`` file, within the export rate limit."""
        user_pk = request.user.pk
        if user_pk is None:  # LoginRequiredMixin makes this unreachable
            raise PermissionDenied
        try:
            count_export(user_pk)
        except ExportRateLimitedError as error:
            response = HttpResponse(
                TOO_MANY_EXPORTS, status=429, content_type="text/plain"
            )
            response["Retry-After"] = str(error.retry_after)
            return response
        post = reddit_post(
            config, request.GET.get("week", ""), request.GET.get("poll", "")
        )
        return as_download(
            HttpResponse(post.text, content_type="text/markdown; charset=utf-8"),
            export_filename(post.entity, post.season, "md"),
        )

    @override
    def get_context_data(self, **kwargs: object) -> dict[str, Any]:
        """Add the post text and the links back to the ranking."""
        context = super().get_context_data(**kwargs)
        config = self._config
        week = self.request.GET.get("week", "")
        poll = self.request.GET.get("poll", "")
        post = reddit_post(config, week, poll)
        kept = {k: v for k, v in (("week", week), ("poll", poll)) if v}
        context.update(
            config=config,
            post=post.text,
            download_query=urlencode({**kept, "download": "1"}),
            ranking_query=urlencode(kept),
        )
        return context
