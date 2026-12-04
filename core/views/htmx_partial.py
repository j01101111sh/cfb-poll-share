"""Shared view behaviour for pages whose regions are swapped by htmx (ADR 0004)."""

from typing import override

from django.http import HttpRequest, HttpResponse
from django.utils.cache import patch_vary_headers
from django.views.generic import TemplateView

# htmx 4 sends this header: "partial" for a swap, "full" for a page or history restore.
REQUEST_TYPE_HEADER = "HX-Request-Type"


def wants_partial(request: HttpRequest) -> bool:
    """Return whether htmx asked for part of the page."""
    return request.headers.get(REQUEST_TYPE_HEADER) == "partial"


class HtmxTemplateView(TemplateView):
    """Render ``<template>#<partial>`` for htmx swaps and the whole page otherwise.

    Every response varies on the request-type header, so a browser never serves
    a cached fragment as a whole page when the user goes Back.
    """

    partial_name: str | None = None

    def get_partial_name(self) -> str | None:
        """Return the partial to render for a swap; subclasses may choose by URL."""
        return self.partial_name

    @override
    def get_template_names(self) -> list[str]:
        """Return the partial's template names for a swap, else the page's."""
        names = super().get_template_names()
        partial = self.get_partial_name()
        if partial is not None and wants_partial(self.request):
            return [f"{name}#{partial}" for name in names]
        return names

    @override
    def dispatch(
        self, request: HttpRequest, *args: object, **kwargs: object
    ) -> HttpResponse:
        """Add ``Vary: HX-Request-Type`` to the response."""
        response = super().dispatch(request, *args, **kwargs)
        patch_vary_headers(response, (REQUEST_TYPE_HEADER,))
        return response
