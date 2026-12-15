"""Sphinx configuration for the project documentation site (ADR 0010)."""

from __future__ import annotations

project = "CFB Poll Share"
author = "CFB Poll Share contributors"

extensions = ["myst_parser", "sphinxcontrib.mermaid"]
source_suffix = {".md": "markdown"}
root_doc = "index"
exclude_patterns = ["_build", "adr/0000-template.md", "images/README.md"]
# ```mermaid fences render as diagrams (the same fences render on GitHub).
myst_fence_as_directive = ["mermaid"]

# Markdown features the existing docs rely on: task lists, colon fences and raw
# <img> tags (html_image turns them into image nodes so Sphinx copies the files
# and -W fails the build on a missing one).
myst_enable_extensions = ["colon_fence", "html_image", "tasklist"]
myst_heading_anchors = 3
# Links such as ../README.md or ../config/csp.py point at repo files outside
# docs/. They stay as plain text in the site rather than warning.
suppress_warnings = ["myst.xref_missing"]

html_theme = "furo"
html_title = project
html_static_path = ["_static"]
# Light-blue tile: the main site is dark blue and the admin is red (docs/site-icons.md).
html_favicon = "_static/icon.svg"
