"""Shared helpers for builders whose add and remove buttons swap in place with htmx."""

from typing import Any

from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.utils.cache import patch_vary_headers

from core.views.htmx_partial import REQUEST_TYPE_HEADER, wants_partial


def render_builder(
    request: HttpRequest, page: str, update: str, context: dict[str, Any]
) -> HttpResponse:
    """Draw the whole ``page``, or only the ``update`` fragment for an htmx swap.

    The response varies on the request type, so a cached fragment is never
    served as the page when the member goes Back.
    """
    template = update if wants_partial(request) else page
    response = render(request, template, context)
    patch_vary_headers(response, (REQUEST_TYPE_HEADER,))
    return response


def count_words(count: int, noun: str) -> str:
    """Return ``count`` with ``noun`` pluralized, such as "1 rule" or "3 rules"."""
    return f"{count} {noun}" + ("" if count == 1 else "s")
