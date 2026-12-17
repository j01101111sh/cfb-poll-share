---
name: pr-workflow
description: Branch naming, issue numbering, PR formatting, Definition of Done checks, and review/merge rules. Use when starting a GitHub issue, creating a branch, handling an ambiguous issue, or opening a pull request.
---

# Issue, Branch & PR Workflow

## Issue Numbering & Scope

- Plan and epic order live in `docs/PLAN.md` (epics E1-E13; issue IDs like `E5-07`).
- Issues filed on or after 2026-12-09 are plain issues with no epic or ID; use the GitHub issue number instead.
- One issue per PR. No unrelated refactors.
- If an issue is ambiguous or conflicts with `CLAUDE.md`, an ADR, or `docs/PLAN.md`, comment on the issue with questions instead of guessing. Open a separate issue for each open question.
- Assign Josh to an issue only when it requires action from him.

## Branching & Commits

- Never commit directly to `main`.
- Branch from `main`:
  - Epic issue: `<issue-id>-<short-slug>` (e.g., `e5-07-team-season-stats`)
  - Plain issue: `<issue-number>-<short-slug>` (e.g., `472-docs-website`)
- Commit in small steps with descriptive messages.

## Pre-Push Verification

- Run `scripts/check.sh` (add `--frontend` if templates, TypeScript, Tailwind, or E2E files changed).
- If a check fails for a reason outside your change, report it in the PR body — do not invent a workaround.

## Pull Request Requirements

- Read `docs/definition-of-done.md`; every PR must meet it.
- PR title:
  - Epic issue: `[E5-07] <issue title>`
  - Plain issue: `<issue title>`
- PR body must include:
  - Issue link (`Closes #N`)
  - What changed
  - How to test it by hand
  - Anything you are unsure about
  - Justification for any new dependency added with `uv add`
  - CFBD calls per run and per month if labelled `quota-impact`
  - Proof of a no-lookahead test if labelled `model-integrity`
  - Ticked Definition of Done checklist
- Josh merges PRs himself. Do not enable auto-merge.
