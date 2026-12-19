"""Template tag that renders the ops sub navigation.

Usage::

    {% load ops_nav %}
    {% ops_nav %}
"""

from django import template

from core.services.ops_nav import OpsNavItem, build_ops_nav

register = template.Library()


@register.inclusion_tag("core/ops_nav.html", takes_context=True)
def ops_nav(context: template.Context) -> dict[str, list[OpsNavItem]]:
    """Return the tabs for the page being rendered."""
    request = context.get("request")
    match = getattr(request, "resolver_match", None)
    name = f"{match.app_name}:{match.url_name}" if match else ""
    return {"ops_tabs": build_ops_nav(name)}
