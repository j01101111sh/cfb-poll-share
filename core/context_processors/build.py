"""Context that shows which build is running."""

from django.http import HttpRequest

from core.services.build_info import BuildInfo, get_build_info


def build(request: HttpRequest) -> dict[str, BuildInfo]:
    """Add ``build_info`` (version and commit) for the footer and admin."""
    return {"build_info": get_build_info()}
