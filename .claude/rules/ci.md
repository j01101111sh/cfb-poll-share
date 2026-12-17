---
paths:
  - ".github/workflows/**"
  - "docs/ci.md"
---

# CI Checks

- Required CI job names are `ruff`, `ty`, `pytest`, `frontend`, and `pre-commit`. Keep these job names stable.
- `pre-commit` in CI fails if any hook rewrites a file.
- See `docs/ci.md` for workflow details before modifying CI configuration.
