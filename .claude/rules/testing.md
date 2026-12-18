---
paths:
  - "**/tests/**"
  - "conftest.py"
  - "**/conftest.py"
---

# Testing Conventions

- Setup, factories, recorded CFBD responses, frozen clock, and task backends are documented in `docs/testing.md`.
- Every feature ships with `pytest-django` tests in the same PR. Never delete, skip, or weaken an existing test to make a suite pass.
- Every bug fix adds a regression test that fails before the fix.
- Tests never touch the network; CFBD responses come from recorded JSON fixtures.
- Test time-dependent logic (locks, schedules, season boundaries) on a frozen clock.
- New views and exports require permission tests covering: owner, other user, staff, and anonymous.
- `pytest` runs in parallel and enforces coverage gates; pass `--no-cov` when running a subset (`uv run pytest -q --tb=short --no-cov <path>`).
