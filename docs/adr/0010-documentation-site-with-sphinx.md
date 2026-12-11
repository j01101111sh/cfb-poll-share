# 0010. Documentation site with Sphinx and MyST

- Status: Accepted
- Date: 2026-12-11
- Issue: #472
- Deciders: `j01101111sh`

## Context

`docs/` holds about 100 Markdown pages plus the ADRs, one generated page
(`configuration.md`) and screenshots. They are readable on GitHub but have no
navigation, search or theme. #472 asks for a browsable, searchable site built
from that folder as it is.

Constraints:

- **Reuse the Markdown.** No page is rewritten. Relative links between pages,
  tables, task lists and ```` ```mermaid ```` fences (used in `ingestion.md` and
  ADR 0005) must keep working on GitHub and on the site.
- **Python 3.14 and uv.** Dependencies go in `pyproject.toml` and `uv.lock`.
  The tool must not need Node, and must stay out of the production image.
- **Private by default.** The pages hold invented demo data only (see
  `docs/images/README.md`), but publishing is a separate decision for Josh.

## Options considered

### Option A: Sphinx with MyST and Furo (chosen)

- Pro: Markdown through `myst-parser`; client-side search built in; a sidebar
  tree from `toctree`; `-W` turns every broken cross-reference into a build
  error; `sphinxcontrib-mermaid` draws the existing diagrams; Furo is
  responsive and has a dark mode (the app has one).
- Con: navigation is declared in a `toctree` in `docs/index.md`, so a new page
  must be listed there; the build fails on a page missing from it. Four
  packages, all in a separate `docs` dependency group.

### Option B: MkDocs with Material

- Pro: simplest config, good search, navigation from the folder.
- Con: Material is in maintenance mode, and MkDocs 2.0 is a rewrite that drops
  plugins, so the stack's future is uncertain. Broken-link checking is weaker.

### Option C: Docusaurus, VitePress or similar

- Con: needs Node at build time and a second toolchain for a Python project.

## Decision

Use Sphinx with `myst-parser`, `furo` and `sphinxcontrib-mermaid`, installed in
the `docs` uv dependency group (`uv sync --group docs`). Configuration is
`docs/conf.py`; the page tree is `docs/index.md`. The existing Markdown is
unchanged. Links to files outside `docs/` (for example `../config/csp.py`)
render as plain text. `docs/images/README.md` and the ADR template are
excluded from the build.

Build with `uv run --group docs sphinx-build -W --keep-going -b html docs docs/_build/html`.
CI runs this build as a `docs` job and uploads the HTML as an artifact. It is
not a required check.

The site deploys to GitHub Pages from `.github/workflows/docs-pages.yml`, which
builds on every push to `main` that changes `docs/` and publishes the HTML.
The repository's Pages source must be set to "GitHub Actions" (Settings →
Pages) once.

## Consequences

- Adding a page means adding it to `docs/index.md`.
- Links to code files from the docs are not clickable on the site.
- A later switch of tool is cheap because the Markdown is untouched.

## Validation

- `sphinx-build -W` passes with no warnings on all pages and ADRs.
- The `docs` CI job runs on every pull request.
