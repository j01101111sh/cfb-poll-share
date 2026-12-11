"""Template filter that renders member-written Markdown safely.

Usage::

    {% load markdown_text %}
    {{ post.body|markdown_body }}
"""

from django import template
from django.utils.safestring import SafeString

from core.services.markdown_text import render_markdown

register = template.Library()


@register.filter
def markdown_body(value: str) -> SafeString:
    """Render ``value`` with the safe Markdown subset (never raw HTML)."""
    return render_markdown(str(value))
