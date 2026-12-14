"""Template tag that asks whether an optional feature is switched on.

Usage::

    {% load features %}
    {% feature "forum" as forum_on %}
    {% if forum_on %}...{% endif %}
"""

from django import template

from core.services import features

register = template.Library()


@register.simple_tag
def feature(name: str) -> bool:
    """Return whether the feature called ``name`` is on."""
    return features.is_enabled(name)
