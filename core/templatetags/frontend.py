"""Template tags that link the built TypeScript and Tailwind bundle.

Usage::

    {% load frontend %}
    {% frontend_entry "frontend/src/styles/main.css" %}
    {% frontend_entry "frontend/src/main.ts" %}
    <img src="{% frontend_asset 'frontend/src/img/logo.svg' %}" alt="">

The tags emit only external ``<script src>`` and ``<link href>`` elements, so
pages need no inline script or style under the CSP.
"""

from django import template
from django.utils.html import format_html, format_html_join
from django.utils.safestring import SafeString

from core.services.frontend_manifest import asset_url, entry_assets

register = template.Library()


@register.simple_tag
def frontend_entry(name: str) -> SafeString:
    """Render the stylesheet, preload and module script tags for entry ``name``."""
    assets = entry_assets(name)
    tags = [
        *(
            format_html('<link rel="stylesheet" href="{}">', u)
            for u in assets.stylesheets
        ),
        *(
            format_html('<link rel="modulepreload" href="{}">', u)
            for u in assets.preloads
        ),
        *(
            format_html('<script type="module" src="{}"></script>', u)
            for u in assets.scripts
        ),
    ]
    # Each tag is already escaped by format_html, so "{}" passes it through.
    return format_html_join("\n", "{}", ((tag,) for tag in tags))


@register.simple_tag
def frontend_asset(name: str) -> str:
    """Return the static URL of the built file for manifest entry ``name``."""
    return asset_url(name)
