<!-- markdownlint-disable-file MD041 -->
<!--
Title: [E5-07] <issue title>
One issue per PR. Branch: <issue-id>-<short-slug>, e.g. e5-07-team-season-stats
-->

Closes #

## What changed

<!-- A short summary of the change and why it is shaped this way. -->

## How to test by hand

<!-- Steps a reviewer can follow, with expected results. -->

1.

## Unsure about

<!-- Open questions, trade-offs, or anything you want a second opinion on.
Write "Nothing" if there is nothing. -->

## New dependencies

<!-- For each package added with `uv add` or npm, say why it is needed.
Write "None" if there are none. -->

## Data protection notes

<!-- Delete the lines that do not apply. -->

- `model-integrity`: the test proving no lookahead is `...`
- `quota-impact`: CFBD calls per run: `...`, per month: `...`

## Definition of Done

<!-- From docs/definition-of-done.md. Tick each item, or mark it N/A with a
reason. If a command does not exist yet because its E1 issue has not landed,
say so here. -->

### Scope

- [ ] The PR closes exactly one issue (`Closes #N`) and has no unrelated
      refactors.
- [ ] The branch is named `<issue-id>-<short-slug>` and the PR title is
      `[E5-07] <issue title>`.
- [ ] Every acceptance criterion in the issue is met, or the PR says which
      ones are not and why.

### Quality checks

- [ ] Tests: `uv run pytest`
- [ ] Lint and format: `uv run ruff check .` and
      `uv run ruff format --check .`
- [ ] Types, strict, zero errors: `uv run ty check`
- [ ] System check: `uv run python manage.py check`
- [ ] Migrations: `uv run python manage.py makemigrations --check --dry-run`
- [ ] Frontend, when TypeScript or styles changed: `npm run typecheck` and
      `npm run build`

### Tests

- [ ] New behaviour ships with pytest-django tests in the same PR.
- [ ] No existing test was deleted, skipped or weakened to make it pass.
- [ ] Tests never touch the network. CFBD responses come from recorded JSON
      fixtures.
- [ ] Time-dependent logic (locks, schedules, season boundaries) is tested on
      a frozen clock.
- [ ] A bug fix adds a regression test that fails before the fix.
- [ ] New views and exports have permission tests for owner, other user,
      staff and anonymous.

### Code conventions

- [ ] Code follows the layout in `CLAUDE.md`: one module per model, view,
      service or task, and business logic (including permission checks) in
      `services/`.
- [ ] Every function and method has a docstring, tests included.
- [ ] Every type-checker suppression names a rule code and gives a reason.
- [ ] Logging uses `logging.getLogger(__name__)`. Nothing logs the CFBD key,
      invite tokens, setup tokens or passwords.
- [ ] Tokens, slugs and invite links use `secrets`, never `random`.
- [ ] New settings are read through the typed `env` helper, registered with a
      type, default and description, and added to `.env.example`, and
      `docs/configuration.md` is regenerated.
- [ ] No secrets are committed.
- [ ] Datetimes are stored as aware UTC.
- [ ] Tasks take JSON-serializable arguments only.
- [ ] Migrations and startup hooks are idempotent.
- [ ] Each new dependency was added with `uv add` (or `npm`) and is justified
      in the PR description.

### Templates and UI

- [ ] No inline `<script>` or `style` attributes; the nonce is used only when
      unavoidable.
- [ ] Interactive targets are at least 44×44 px.
- [ ] Pages work at 360 px wide (required for issues labelled `mobile`).

### Data protection

- [ ] `model-integrity` issues: no information from after kickoff reaches a
      pick or a baseline, locked models stay immutable (edits fork a new
      version), and the PR includes a test proving no lookahead.
- [ ] `quota-impact` issues: page requests never call CFBD, calls go through
      the single CFBD client, and the PR states the calls per run and per
      month.

### Documentation

- [ ] A decision that future work must follow is recorded as an ADR in
      `docs/adr/` (required for `type:spike` issues).
- [ ] User-facing or operator-facing changes update the relevant docs.
- [ ] The PR description says what changed, how to test it by hand, and
      anything the author is unsure about.
