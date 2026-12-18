# Project plan

This is the map of the work from an empty repository to the first release (0.1): what each
milestone delivers, which epics and issues make it up, what depends on what,
and the order to pick issues up in.

The GitHub issues are the source of truth. Each issue holds its acceptance
criteria, its dependencies and its current status; this file does not repeat
the criteria. If this file and an issue disagree, the issue wins, and this
file should be fixed in a small PR.

Every issue also inherits the [Definition of Done](definition-of-done.md).
Decisions that later work must follow are recorded in [`adr/`](adr/README.md).

## What 0.1 is

A self-hosted Django app for college football stats, run with one
`docker compose up -d`:

- team and player stat leaderboards
- custom weighted team rankings, compared with the AP, Coaches and CFP polls
- predictive models built from those rankings, whose picks lock before
  kickoff and are graded against Vegas lines and the polls

All data comes from the CollegeFootballData (CFBD) API into a local
PostgreSQL warehouse. Background syncs are the only thing that calls CFBD, and
the default schedule stays well inside the free tier of 1,000 calls a month.
The first release is 0.1.0, a preview for early adopters. A 1.0 release comes later, once the manual test run and the real-device accessibility checks are done, and is tracked in milestone M7.

## Milestones

Each milestone is done when its exit check passes and its P0 issues are
closed. Dates are the due dates on the GitHub milestones.

| Milestone | Due | Epics | Exit check |
| --- | --- | --- | --- |
| [M0 Foundation][M0] | 2027-01-31 | [E1], [E2], [E3], plus [E4-01] | Image boots to the login page on amd64 and arm64; CI green |
| [M1 Data][M1] | 2027-02-28 | [E4], [E5] | A free-tier key syncs the current season; friends join by invite |
| [M2 Leaderboards][M2] | 2027-03-31 | [E6] | Team and player leaderboards pass E2E at 360 px |
| [M3 Rankings][M3] | 2027-04-30 | [E7] | Rankings build, warn, compare with polls and share |
| [M4 Predictions][M4] | 2027-06-30 | [E8], [E9], [E10] | A replay of the 2026 season locks and grades every pick correctly |
| [M5 Analytics & ops][M5] | 2027-07-31 | [E11], [E12] | Profiles, comparator, exports, ops dashboard and backups done |
| [M6 v0.1][M6] | 2027-08-20 | [E13] | 0.1.0 on GHCR with every P0 closed |

[E4-01] (the custom user model) sits in M0 even though its epic is in M1,
because it must be the first migration and [E3-05] depends on it.

## How to pick the next issue

1. Stay in the earliest open milestone.
2. Take an issue whose "Depends on" issues are all closed.
3. Prefer P0 over P1, and P1 over P2. P2 issues may slip past 0.1.
4. Among those, take the lowest ID, but keep the
   [critical path](#critical-path) moving: a slip there moves the release.

The [suggested order](#suggested-order) below applies these rules. Work in
parallel where dependencies allow; the order is a default, not a rule.

### Labels that change how an issue is done

| Label | What it means for the PR |
| --- | --- |
| `type:spike` | Time-boxed decision. The output is an ADR in `docs/adr/`, and later issues follow it. |
| `model-integrity` | Touches locking, immutability or grading. No information from after kickoff may reach a pick or baseline, and the PR includes a test proving no lookahead. |
| `quota-impact` | Changes CFBD call volume. The PR states calls per run and per month. |
| `mobile` | Has mobile acceptance criteria. Verify at 360 px wide. |

Sizes: XS is up to 2 hours, S up to a day, M 2 to 3 days, L about a week
(split it if it grows).

The spikes gate other work, so do them early in their milestone:
[E1-06] (task backend and scheduler), [E1-10] (partial page updates and chart
library), [E5-01] (data model and upsert strategy) and [E8-01] (scores to
margins and win probabilities).

## Critical path

The longest dependency chain to the release, weighted by size (XS = ¼ day,
S = 1, M = 2.5, L = 5). It is 17 issues, about 46.5 working days of back-to-back work:

[E1-01] → [E1-02] → [E3-05] → [E5-02] → [E5-12] → [E5-04] → [E5-07] → [E7-02] → [E8-01] → [E8-02] → [E8-04] → [E9-01] → [E9-02] → [E9-05] → [E10-01] → [E13-04] → [E13-07]

A slip on any of these issues moves the release date. Everything else has
some slack.

## Epics and issues

Flags: `integrity` = `model-integrity`, `quota` = `quota-impact`,
`mobile` = `mobile`, `spike` = `type:spike`.

### E1 Foundation & tooling

Epic issue: [#91][E1] · Milestone: M0 Foundation

**Goal:** A repository where lint, strict type checks, tests and the frontend build pass in CI, with apps, settings, logging and the task worker wired.

**Exit:** A no-op PR to `main` passes every required check.

| ID | Issue | Size | Priority | Flags | Depends on |
| --- | --- | --- | --- | --- | --- |
| [E1-01] | Scaffold the uv project, `config` package and domain apps | S | P0 |  | — |
| [E1-02] | Split settings and add a typed environment helper | S | P0 |  | [E1-01] |
| [E1-03] | Configure ruff, ty and pre-commit | S | P0 |  | [E1-01] |
| [E1-04] | Set up pytest-django, factories and offline fixtures | S | P0 |  | [E1-02] |
| [E1-05] | Build the CI pipeline in GitHub Actions | M | P0 |  | [E1-03], [E1-04], [E1-08] |
| [E1-06] | Spike: choose the task backend and scheduler | S | P0 | spike | [E1-01] |
| [E1-07] | Wire the task framework, worker and scheduler | M | P0 |  | [E1-02], [E1-06] |
| [E1-08] | Set up the TypeScript 7.0 and Tailwind build | M | P0 |  | [E1-01] |
| [E1-09] | Build the responsive base layout and UI partials | M | P0 | mobile | [E1-08], [E3-03] |
| [E1-10] | Spike: partial page updates and chart library | S | P0 | spike | [E1-09] |
| [E1-11] | Configure logging and secret redaction | S | P0 |  | [E1-02] |
| [E1-12] | Add PR templates, issue forms and the ADR folder | XS | P1 |  | [E1-01] |

### E2 Containerization & distribution

Epic issue: [#92][E2] · Milestone: M0 Foundation

**Goal:** One image anyone can pull and run with `docker compose up`, published for amd64 and arm64.

**Exit:** A tagged release produces a GHCR image that boots to the login page on both architectures with no manual steps.

| ID | Issue | Size | Priority | Flags | Depends on |
| --- | --- | --- | --- | --- | --- |
| [E2-01] | Write the multi-stage Dockerfile | M | P0 |  | [E1-02], [E1-08] |
| [E2-02] | Build the container entrypoint and role commands | M | P0 |  | [E2-01], [E1-07] |
| [E2-03] | Write the Compose stack | S | P0 |  | [E2-02], [E2-04] |
| [E2-04] | Add health and readiness endpoints | S | P0 |  | [E1-07] |
| [E2-05] | Publish multi-arch images to GHCR | M | P0 |  | [E2-01], [E1-05] |
| [E2-06] | Smoke-test the built image in CI | S | P0 |  | [E2-03], [E2-05] |

### E3 Configuration, proxy & security

Epic issue: [#93][E3] · Milestone: M0 Foundation

**Goal:** The same image works on localhost, a LAN IP, Tailscale or behind a reverse proxy, with security settings derived rather than hand-tuned.

**Exit:** The app runs on `http://localhost:8000` and behind an HTTPS proxy with no setting changed except `APP_BASE_URL`, and with zero CSP violations.

| ID | Issue | Size | Priority | Flags | Depends on |
| --- | --- | --- | --- | --- | --- |
| [E3-01] | Derive host, CSRF and proxy settings from `APP_BASE_URL` | M | P0 |  | [E1-02] |
| [E3-02] | Generate and persist a secret key on first run | S | P0 |  | [E2-02] |
| [E3-03] | Enforce a strict Content Security Policy | S | P0 |  | [E1-08] |
| [E3-04] | Harden security settings and audit dependencies | S | P1 |  | [E3-01], [E1-05] |
| [E3-05] | Add runtime settings with env-over-database precedence | M | P0 |  | [E1-02], [E4-01] |

### E4 Accounts & multi-user access

Epic issue: [#94][E4] · Milestone: M1 Data

**Goal:** A host can claim the instance, invite friends with links and control who signs up.

**Exit:** On a fresh install the host bootstraps an admin, creates a single-use invite and a friend signs up with it; a second use of the link fails.

| ID | Issue | Size | Priority | Flags | Depends on |
| --- | --- | --- | --- | --- | --- |
| [E4-01] | Create the custom user model as the first migration | S | P0 |  | [E1-01] |
| [E4-02] | Build login, logout and password flows | M | P0 |  | [E4-01], [E1-09] |
| [E4-03] | Bootstrap the first admin from env or a setup screen | M | P0 |  | [E4-02], [E2-02] |
| [E4-04] | Enforce `REGISTRATION_MODE` | S | P0 |  | [E4-02], [E3-05] |
| [E4-05] | Build the invite model and redemption service | M | P0 |  | [E4-01] |
| [E4-06] | Build the invite management page | M | P0 | mobile | [E4-05], [E3-01], [E1-09] |
| [E4-07] | Build invite redemption and signup | S | P0 |  | [E4-04], [E4-05] |
| [E4-08] | Add profile settings and account deletion | S | P2 |  | [E4-02] |
| [E4-09] | Rate-limit open signup | S | P1 |  | [E4-04], [E4-07] |

### E5 CFBD ingestion & data warehouse

Epic issue: [#95][E5] · Milestone: M1 Data

**Goal:** A local PostgreSQL warehouse of CFBD data, refreshed by background tasks and never by page requests, that is safe on the free tier.

**Exit:** A fresh install with a free key syncs the current season, shows remaining quota, and the default schedule projects under 60% of the monthly limit.

| ID | Issue | Size | Priority | Flags | Depends on |
| --- | --- | --- | --- | --- | --- |
| [E5-01] | Spike: data model, stat storage and upsert strategy | S | P0 | spike | [E1-01] |
| [E5-02] | Build the typed CFBD client and call ledger | M | P0 | quota | [E1-04], [E1-11], [E3-05] |
| [E5-03] | Add the StatDefinition model and idempotent seed | M | P0 |  | [E5-01], [E2-02] |
| [E5-04] | Sync conferences, teams and season memberships | M | P0 | quota | [E5-01], [E5-12] |
| [E5-05] | Sync games with UTC kickoffs and status | M | P0 | integrity, quota | [E5-04] |
| [E5-06] | Sync players and season rosters | M | P0 | quota | [E5-04] |
| [E5-07] | Sync team season and advanced stats | L | P0 | quota | [E5-03], [E5-04] |
| [E5-08] | Sync game-level team and player stats | L | P0 | quota | [E5-03], [E5-05], [E5-06] |
| [E5-09] | Sync player season stats | M | P0 | quota | [E5-03], [E5-06] |
| [E5-10] | Sync AP, Coaches and CFP polls | S | P0 | integrity, quota | [E5-05] |
| [E5-11] | Sync consensus betting lines | M | P0 | integrity, quota | [E5-05] |
| [E5-12] | Build the sync framework and SyncRun ledger | M | P0 |  | [E5-02], [E1-07] |
| [E5-13] | Resolve the current season and run the first sync | S | P0 | quota | [E5-05], [E5-12] |
| [E5-14] | Schedule weekly in-season incremental syncs | M | P0 | quota | [E5-07], [E5-11], [E5-13], [E5-16] |
| [E5-15] | Add opt-in historical backfill with a call estimate | M | P0 | quota | [E5-13], [E5-16] |
| [E5-16] | Monitor quota with `/info` and enforce a budget guard | M | P0 | quota | [E5-02], [E5-12] |
| [E5-17] | Add post-sync data quality checks | S | P2 |  | [E5-05], [E5-07] |
| [E5-18] | Squash data model migrations into fresh initial migrations | S | P1 |  | [E5-05], [E5-06], [E5-10], [E5-11] |
| [E5-19] | Archive raw CFBD responses (RawResponse) | M | P1 |  | [E5-02], [E5-12] |
| [E5-20] | Record real CFBD responses and verify the sync parsers | M | P1 | quota | [E5-02] |
| [E5-21] | Seed the dev database from recorded CFBD responses | M | P2 |  | [E5-20] |
| [E5-24] | Seed the dev database from per-season snapshots in a release | M | P2 |  | [E5-21] |

### E6 Team & player stat leaderboards

Epic issue: [#96][E6] · Milestone: M2 Leaderboards

**Goal:** Sortable, paginated team and player leaderboards with conference, division, position and qualifier filters that work at 360 px.

**Exit:** Both leaderboards pass the E2E suite at desktop and mobile widths.

| ID | Issue | Size | Priority | Flags | Depends on |
| --- | --- | --- | --- | --- | --- |
| [E6-01] | Build the leaderboard query service | M | P0 |  | [E5-07], [E5-09] |
| [E6-02] | Apply minimum sample-size qualifiers | S | P0 |  | [E6-01], [E5-03] |
| [E6-03] | Build the team leaderboard page | M | P0 |  | [E6-01], [E6-05], [E1-10] |
| [E6-04] | Build the player leaderboard page | M | P0 |  | [E6-02], [E6-03] |
| [E6-05] | Build the mobile table pattern | M | P0 | mobile | [E1-09] |
| [E6-06] | Add a column picker and saved views | S | P2 |  | [E6-03] |
| [E6-07] | Index and cache leaderboard queries | S | P1 |  | [E6-01], [E5-12] |
| [E6-08] | Link leaderboard rows to team and player profiles | S | P2 |  | [E11-02], [E11-03] |
| [E6-09] | Save a per-user default column set for leaderboards | S | P2 |  | [E6-06] |
| [E6-10] | Add points per game and scoring margin from game results | S | P1 |  | [E5-05], [E6-01] |

### E7 Custom weighted ranking builder

Epic issue: [#97][E7] · Milestone: M3 Rankings

**Goal:** Users build, save and share their own weighted team rankings and compare them with the polls.

**Exit:** A user starts from a template, adjusts weights, sees warnings and poll deltas, and shares a `link_only` permalink that another user can open but cannot find in the gallery.

| ID | Issue | Size | Priority | Flags | Depends on |
| --- | --- | --- | --- | --- | --- |
| [E7-01] | Add RankingConfig and RankingComponent models | S | P0 |  | [E5-03], [E4-01] |
| [E7-02] | Build the normalization and scoring engine | L | P0 |  | [E7-01], [E5-07] |
| [E7-03] | Detect duplicate and conflicting stats | M | P0 |  | [E7-02] |
| [E7-04] | Build the ranking builder UI | L | P0 | mobile | [E7-03], [E1-10], [E6-05] |
| [E7-05] | Seed preset starter templates | S | P0 |  | [E7-01] |
| [E7-06] | Build the results page with poll deltas | M | P0 |  | [E7-02], [E5-10], [E6-05] |
| [E7-07] | Enforce ownership and visibility | M | P0 |  | [E7-01], [E4-02] |
| [E7-08] | Add shareable permalinks | S | P0 |  | [E7-06], [E7-07] |
| [E7-09] | Add a public rankings gallery and forking | S | P2 |  | [E7-07] |
| [E7-10] | Cache ranking computations | S | P1 |  | [E7-02], [E5-12] |
| [E7-11] | Compute rankings as of a past week from game-level stats | M | P2 | integrity | [E5-08], [E7-06] |

### E8 Predictive models & pre-kickoff locking

Epic issue: [#98][E8] · Milestone: M4 Predictions

**Goal:** Users turn a ranking into a predictive model whose picks freeze before kickoff and can never be edited.

**Exit:** In the replay harness (E9-07), every graded pick was locked before its kickoff, and editing a locked model forks a new version.

| ID | Issue | Size | Priority | Flags | Depends on |
| --- | --- | --- | --- | --- | --- |
| [E8-01] | Spike: turn composite scores into margins and win probabilities | S | P0 | integrity, spike | [E7-02] |
| [E8-02] | Add the PredictiveModel model and classification flow | M | P0 | integrity | [E8-01], [E7-01] |
| [E8-03] | Make models immutable after the first lock; fork new versions | M | P0 | integrity | [E8-02] |
| [E8-04] | Build team score snapshots and pick generation | L | P0 | integrity | [E8-02], [E5-05], [E5-10], [E5-11] |
| [E8-05] | Lock picks before kickoff with a scheduled sweep | L | P0 | integrity | [E8-04], [E1-07], [E5-14] |
| [E8-06] | Handle cancelled, postponed and moved games | S | P1 | integrity | [E8-05] |
| [E8-07] | Build the classification and HFA form | M | P0 |  | [E8-04], [E7-06] |
| [E8-08] | Build the upcoming picks view | S | P0 | mobile | [E8-05] |
| [E8-09] | Record an append-only model audit log | S | P1 | integrity | [E8-05] |

### E9 Grading & evaluation

Epic issue: [#99][E9] · Milestone: M4 Predictions

**Goal:** Every locked pick is graded automatically after each sync and compared fairly with Vegas and the polls.

**Exit:** The replay harness grades a full recorded season, and running it again produces identical results.

| ID | Issue | Size | Priority | Flags | Depends on |
| --- | --- | --- | --- | --- | --- |
| [E9-01] | Chain grading to completed syncs | M | P0 | integrity | [E5-12], [E8-04] |
| [E9-02] | Grade picks idempotently and re-grade on corrections | M | P0 | integrity | [E9-01], [E9-03] |
| [E9-03] | Implement the evaluation metrics | S | P0 |  | [E8-01] |
| [E9-04] | Grade against Vegas and poll baselines on matched subsets | M | P0 | integrity | [E9-03], [E5-10], [E5-11] |
| [E9-05] | Aggregate season and weekly results | M | P0 |  | [E9-02], [E9-04] |
| [E9-06] | Add optional historical calibration backtests | L | P2 | integrity, quota | [E5-08], [E5-15], [E9-03] |
| [E9-07] | Build a season replay harness | M | P0 | integrity | [E8-05], [E9-02] |

### E10 Model scorecards & predictive leaderboard

Epic issue: [#100][E10] · Milestone: M4 Predictions

**Goal:** Every model has a scorecard, and models compete on a leaderboard that compares like with like.

**Exit:** Scorecard and leaderboard show replay-harness results correctly at desktop and mobile widths.

| ID | Issue | Size | Priority | Flags | Depends on |
| --- | --- | --- | --- | --- | --- |
| [E10-01] | Build the model scorecard | M | P0 |  | [E9-05], [E8-08] |
| [E10-02] | Chart cumulative weekly accuracy | M | P0 |  | [E10-01], [E1-10] |
| [E10-03] | Build the graded game log | M | P0 | mobile | [E9-02], [E6-05] |
| [E10-04] | Build the group-aware predictive leaderboard | M | P0 |  | [E9-05], [E3-05] |
| [E10-05] | Rank leaderboard entries against matched baselines | S | P1 | integrity | [E10-04] |

### E11 Profiles, matchups & exports

Epic issue: [#101][E11] · Milestone: M5 Analytics & ops

**Goal:** Deeper analysis pages, plus a way to get data out of the app.

**Exit:** Team and player profiles, the comparator and every export pass the E2E suite, and a 10,000-row export streams without memory growth.

| ID | Issue | Size | Priority | Flags | Depends on |
| --- | --- | --- | --- | --- | --- |
| [E11-01] | Build split and trend query services | M | P0 |  | [E5-08] |
| [E11-02] | Build the team profile page | L | P0 | mobile | [E11-01], [E6-05], [E1-10] |
| [E11-03] | Build the player profile page | M | P0 | mobile | [E11-02], [E5-09] |
| [E11-04] | Build the head-to-head matchup comparator | M | P0 | mobile | [E11-02], [E8-04] |
| [E11-05] | Add streaming CSV and JSON exports | M | P0 |  | [E6-01], [E7-06], [E10-03] |
| [E11-06] | Add team and player search | S | P2 |  | [E5-06] |
| [E11-07] | Build the home page | S | P2 |  | [E6-03], [E7-09] |
| [E11-08] | Export rankings to Excel and Reddit post format | M | P2 |  | [E11-05], [E7-06], [E7-07] |

### E12 Admin & operations

Epic issue: [#102][E12] · Milestone: M5 Analytics & ops

**Goal:** A host runs the instance without a shell: quota, syncs and task health in view, the key managed in the admin, and backups in place.

**Exit:** From the admin alone, a host sets a key, runs a sync and sees quota drop; a backup restores into a new stack.

| ID | Issue | Size | Priority | Flags | Depends on |
| --- | --- | --- | --- | --- | --- |
| [E12-01] | Build the operations dashboard | M | P0 |  | [E5-12], [E5-16], [E2-04] |
| [E12-02] | Manage the CFBD key in the admin | S | P0 |  | [E3-02], [E3-05], [E5-02] |
| [E12-03] | Add manual sync and the backfill wizard | M | P1 | quota | [E5-15], [E12-01] |
| [E12-04] | Add backup and restore tooling | S | P1 |  | [E2-03] |
| [E12-05] | Show versions and document upgrades | S | P2 |  | [E2-05] |
| [E12-06] | Add opt-in error reporting | XS | P2 |  | [E1-11] |
| [E12-07] | Show lock sweeps and missed locks on the ops dashboard | S | P1 |  | [E8-05], [E12-01] |

### E13 Documentation, QA & first release

Epic issue: [#103][E13] · Milestone: M6 v0.1

**Goal:** Documented, tested end to end, and released.

**Exit:** A v0.1.0 tag is published to GHCR with every P0 issue closed and the E2E suite green on both architectures.

| ID | Issue | Size | Priority | Flags | Depends on |
| --- | --- | --- | --- | --- | --- |
| [E13-01] | Write the self-hosting guide | M | P0 |  | [E2-05], [E3-01], [E4-06] |
| [E13-02] | Generate the configuration reference | S | P1 |  | [E1-02], [E3-05] |
| [E13-03] | Write the user guide | M | P1 |  | [E7-04], [E10-04] |
| [E13-04] | Build the end-to-end test suite | L | P0 |  | [E2-06], [E9-07], [E10-01] |
| [E13-05] | Run an accessibility and mobile QA pass | M | P0 | mobile | [E6-05], [E7-04], [E10-03] |
| [E13-06] | Run performance and query-count checks | S | P1 |  | [E6-07], [E7-10], [E9-07] |
| [E13-07] | Define the release process and ship 0.1 | S | P0 |  | [E13-01], [E13-04], [E2-05] |
| [E13-08] | Cover key pages at 360 px in the E2E suite | S | P1 | mobile | [E13-04] |
| [E13-09] | Fix docs that no longer match main | XS | P2 |  | — |
| [E13-10] | Add a favicon and web app manifest | S | P2 | mobile | — |

### E14 Future features & backlog

Epic issue: [#354][E14] · Milestone: none (backlog)

**Goal:** A standing home for ideas and follow-ups that come up after the plan was written, so they are not attached to closed epics.

**Exit:** None. This epic stays open for the life of the project. Issues move into a milestone when they are scheduled.

New feature ideas and non-urgent follow-ups are filed as `[E14-NN]` issues and added as sub-issues of #354. Bugs and gaps in an epic that is still open belong in that epic.

| ID | Issue | Size | Priority | Flags | Depends on |
| --- | --- | --- | --- | --- | --- |
| [E14-01] | Show a progress bar for backfills and exports | M | P2 | quota-impact | — |
| [E14-02] | Log backfill and export runs to a file in dev | S | P2 |  | — |
| [E14-03] | Fix completion and field goal percent showing 0.7% instead of 65.8% | XS | P1 |  | — |
| [E14-04] | Reorder columns on leaderboards | S | P2 |  | [E6-09] |
| [E14-05] | Add net versions of efficiency stats | M | P2 |  | — |
| [E14-06] | Add strength of schedule, strength of record, and raw wins and losses | L | P2 |  | — |
| [E14-07] | Add manual ranking mode | L | P2 |  | — |
| [E14-08] | Fix local VS Code dev container setup | S | P2 |  | — |
| [E14-09] | Store remaining CFBD game stats and stop warning on ignored averages | S | P2 |  | — |
| [E14-10] | Add per game stat points ranking system | L | P2 | model-integrity | [E14-12] |
| [E14-11] | Add human assisted polls | L | P2 | model-integrity | [E14-07] |
| [E14-12] | Add algebraic formula rankings | L | P2 | model-integrity | — |
| [E14-13] | Add computer ratings for comparison (SP+, FPI) | L | P2 | quota-impact | [E14-06] |
| [E14-14] | Combine rankings into one consensus ranking | M | P2 | model-integrity | [E14-17] |
| [E14-15] | Add conference strength | M | P2 | model-integrity | [E14-13] |
| [E14-16] | Add BCS-style comparison | L | P2 | model-integrity | [E14-13], [E14-06] |
| [E14-17] | Add multi step rankings (offense and defense, then combined) | L | P2 | model-integrity | [E14-12] |
| [E14-18] | Blend prior-season stats into rankings (whole or decaying) | M | P2 | model-integrity | — |
| [E14-19] | Seed the dev database from CFBD web exporter CSVs | L | P2 |  | [E5-21], [E5-20] |
| [E14-20] | Add model-picked playoff brackets (12 and 24 team) | L | P2 | model-integrity | — |

## Suggested order

A dependency-safe order within each milestone, P0 first. Each issue's
dependencies come earlier in the list or in an earlier milestone.

**M0 Foundation** (24 issues)

1. [E1-01] Scaffold the uv project, `config` package and domain apps
2. [E1-02] Split settings and add a typed environment helper
3. [E1-03] Configure ruff, ty and pre-commit
4. [E1-04] Set up pytest-django, factories and offline fixtures
5. [E1-06] Spike: choose the task backend and scheduler
6. [E1-07] Wire the task framework, worker and scheduler
7. [E1-08] Set up the TypeScript 7.0 and Tailwind build
8. [E1-05] Build the CI pipeline in GitHub Actions
9. [E1-11] Configure logging and secret redaction
10. [E2-01] Write the multi-stage Dockerfile
11. [E2-02] Build the container entrypoint and role commands
12. [E2-04] Add health and readiness endpoints
13. [E2-03] Write the Compose stack
14. [E2-05] Publish multi-arch images to GHCR
15. [E2-06] Smoke-test the built image in CI
16. [E3-01] Derive host, CSRF and proxy settings from `APP_BASE_URL`
17. [E3-02] Generate and persist a secret key on first run
18. [E3-03] Enforce a strict Content Security Policy
19. [E1-09] Build the responsive base layout and UI partials
20. [E1-10] Spike: partial page updates and chart library
21. [E4-01] Create the custom user model as the first migration
22. [E3-05] Add runtime settings with env-over-database precedence
23. [E1-12] Add PR templates, issue forms and the ADR folder
24. [E3-04] Harden security settings and audit dependencies

**M1 Data** (26 issues)

1. [E4-02] Build login, logout and password flows
2. [E4-03] Bootstrap the first admin from env or a setup screen
3. [E4-04] Enforce `REGISTRATION_MODE`
4. [E4-05] Build the invite model and redemption service
5. [E4-06] Build the invite management page
6. [E4-07] Build invite redemption and signup
7. [E5-01] Spike: data model, stat storage and upsert strategy
8. [E5-02] Build the typed CFBD client and call ledger
9. [E5-03] Add the StatDefinition model and idempotent seed
10. [E5-12] Build the sync framework and SyncRun ledger
11. [E5-04] Sync conferences, teams and season memberships
12. [E5-05] Sync games with UTC kickoffs and status
13. [E5-06] Sync players and season rosters
14. [E5-07] Sync team season and advanced stats
15. [E5-08] Sync game-level team and player stats
16. [E5-09] Sync player season stats
17. [E5-10] Sync AP, Coaches and CFP polls
18. [E5-11] Sync consensus betting lines
19. [E5-13] Resolve the current season and run the first sync
20. [E5-16] Monitor quota with `/info` and enforce a budget guard
21. [E5-14] Schedule weekly in-season incremental syncs
22. [E5-15] Add opt-in historical backfill with a call estimate
23. [E4-08] Add profile settings and account deletion
24. [E5-17] Add post-sync data quality checks
25. [E5-18] Squash data model migrations into fresh initial migrations
26. [E5-19] Archive raw CFBD responses (RawResponse)

**M2 Leaderboards** (8 issues)

1. [E6-01] Build the leaderboard query service
2. [E6-02] Apply minimum sample-size qualifiers
3. [E6-05] Build the mobile table pattern
4. [E6-03] Build the team leaderboard page
5. [E6-04] Build the player leaderboard page
6. [E6-07] Index and cache leaderboard queries
7. [E6-06] Add a column picker and saved views
8. [E6-09] Save a per-user default column set for leaderboards

**M3 Rankings** (10 issues)

1. [E7-01] Add RankingConfig and RankingComponent models
2. [E7-02] Build the normalization and scoring engine
3. [E7-03] Detect duplicate and conflicting stats
4. [E7-04] Build the ranking builder UI
5. [E7-05] Seed preset starter templates
6. [E7-06] Build the results page with poll deltas
7. [E7-07] Enforce ownership and visibility
8. [E7-08] Add shareable permalinks
9. [E7-10] Cache ranking computations
10. [E7-09] Add a public rankings gallery and forking

**M4 Predictions** (24 issues)

1. [E5-20] Record real CFBD responses and verify the sync parsers
2. [E5-21] Seed the dev database from recorded CFBD responses
3. [E5-24] Seed the dev database from per-season snapshots in a release
4. [E8-01] Spike: turn composite scores into margins and win probabilities
5. [E8-02] Add the PredictiveModel model and classification flow
6. [E8-03] Make models immutable after the first lock; fork new versions
7. [E8-04] Build team score snapshots and pick generation
8. [E8-05] Lock picks before kickoff with a scheduled sweep
9. [E8-07] Build the classification and HFA form
10. [E8-08] Build the upcoming picks view
11. [E9-01] Chain grading to completed syncs
12. [E9-03] Implement the evaluation metrics
13. [E9-02] Grade picks idempotently and re-grade on corrections
14. [E9-04] Grade against Vegas and poll baselines on matched subsets
15. [E9-05] Aggregate season and weekly results
16. [E9-07] Build a season replay harness
17. [E10-01] Build the model scorecard
18. [E10-02] Chart cumulative weekly accuracy
19. [E10-03] Build the graded game log
20. [E10-04] Build the group-aware predictive leaderboard
21. [E8-06] Handle cancelled, postponed and moved games
22. [E8-09] Record an append-only model audit log
23. [E10-05] Rank leaderboard entries against matched baselines
24. [E9-06] Add optional historical calibration backtests

**M5 Analytics & ops** (18 issues)

1. [E11-01] Build split and trend query services
2. [E11-02] Build the team profile page
3. [E11-03] Build the player profile page
4. [E11-04] Build the head-to-head matchup comparator
5. [E11-05] Add streaming CSV and JSON exports
6. [E12-01] Build the operations dashboard
7. [E12-02] Manage the CFBD key in the admin
8. [E12-03] Add manual sync and the backfill wizard
9. [E12-04] Add backup and restore tooling
10. [E11-06] Add team and player search
11. [E12-05] Show versions and document upgrades
12. [E12-06] Add opt-in error reporting
13. [E6-10] Add points per game and scoring margin from game results
14. [E12-07] Show lock sweeps and missed locks on the ops dashboard
15. [E6-08] Link leaderboard rows to team and player profiles
16. [E7-11] Compute rankings as of a past week from game-level stats
17. [E11-07] Build the home page
18. [E11-08] Export rankings to Excel and Reddit post format

**M6 v0.1** (11 issues)

1. [E13-01] Write the self-hosting guide
2. [E13-04] Build the end-to-end test suite
3. [E13-05] Run an accessibility and mobile QA pass
4. [E13-08] Cover key pages at 360 px in the E2E suite
5. [E4-09] Rate-limit open signup
6. [E13-07] Define the release process and ship 0.1
7. [E13-02] Generate the configuration reference
8. [E13-03] Write the user guide
9. [E13-06] Run performance and query-count checks
10. [E13-09] Fix docs that no longer match main
11. [E13-10] Add a favicon and web app manifest

## Keeping this file current

- When an issue is added, split, renumbered or re-milestoned, update its
  epic table, the suggested order and the link list below in the same PR.
- Closing an issue needs no change here; status lives on GitHub.
- New epics get the next free number (`E15`) and a section above.
- New feature ideas go under [E14] as `E14-NN` issues, not under closed epics.

[M0]: https://github.com/j01101111sh/cfb-poll-share/milestone/6
[M1]: https://github.com/j01101111sh/cfb-poll-share/milestone/7
[M2]: https://github.com/j01101111sh/cfb-poll-share/milestone/8
[M3]: https://github.com/j01101111sh/cfb-poll-share/milestone/9
[M4]: https://github.com/j01101111sh/cfb-poll-share/milestone/10
[M5]: https://github.com/j01101111sh/cfb-poll-share/milestone/11
[M6]: https://github.com/j01101111sh/cfb-poll-share/milestone/12
[E1]: https://github.com/j01101111sh/cfb-poll-share/issues/91
[E1-01]: https://github.com/j01101111sh/cfb-poll-share/issues/104
[E1-02]: https://github.com/j01101111sh/cfb-poll-share/issues/105
[E1-03]: https://github.com/j01101111sh/cfb-poll-share/issues/106
[E1-04]: https://github.com/j01101111sh/cfb-poll-share/issues/107
[E1-05]: https://github.com/j01101111sh/cfb-poll-share/issues/108
[E1-06]: https://github.com/j01101111sh/cfb-poll-share/issues/109
[E1-07]: https://github.com/j01101111sh/cfb-poll-share/issues/110
[E1-08]: https://github.com/j01101111sh/cfb-poll-share/issues/111
[E1-09]: https://github.com/j01101111sh/cfb-poll-share/issues/112
[E1-10]: https://github.com/j01101111sh/cfb-poll-share/issues/113
[E1-11]: https://github.com/j01101111sh/cfb-poll-share/issues/114
[E1-12]: https://github.com/j01101111sh/cfb-poll-share/issues/115
[E2]: https://github.com/j01101111sh/cfb-poll-share/issues/92
[E2-01]: https://github.com/j01101111sh/cfb-poll-share/issues/116
[E2-02]: https://github.com/j01101111sh/cfb-poll-share/issues/117
[E2-03]: https://github.com/j01101111sh/cfb-poll-share/issues/118
[E2-04]: https://github.com/j01101111sh/cfb-poll-share/issues/119
[E2-05]: https://github.com/j01101111sh/cfb-poll-share/issues/120
[E2-06]: https://github.com/j01101111sh/cfb-poll-share/issues/121
[E3]: https://github.com/j01101111sh/cfb-poll-share/issues/93
[E3-01]: https://github.com/j01101111sh/cfb-poll-share/issues/122
[E3-02]: https://github.com/j01101111sh/cfb-poll-share/issues/123
[E3-03]: https://github.com/j01101111sh/cfb-poll-share/issues/124
[E3-04]: https://github.com/j01101111sh/cfb-poll-share/issues/125
[E3-05]: https://github.com/j01101111sh/cfb-poll-share/issues/126
[E4]: https://github.com/j01101111sh/cfb-poll-share/issues/94
[E4-01]: https://github.com/j01101111sh/cfb-poll-share/issues/127
[E4-02]: https://github.com/j01101111sh/cfb-poll-share/issues/128
[E4-03]: https://github.com/j01101111sh/cfb-poll-share/issues/129
[E4-04]: https://github.com/j01101111sh/cfb-poll-share/issues/130
[E4-05]: https://github.com/j01101111sh/cfb-poll-share/issues/131
[E4-06]: https://github.com/j01101111sh/cfb-poll-share/issues/132
[E4-07]: https://github.com/j01101111sh/cfb-poll-share/issues/133
[E4-08]: https://github.com/j01101111sh/cfb-poll-share/issues/134
[E4-09]: https://github.com/j01101111sh/cfb-poll-share/issues/314
[E5]: https://github.com/j01101111sh/cfb-poll-share/issues/95
[E5-01]: https://github.com/j01101111sh/cfb-poll-share/issues/135
[E5-02]: https://github.com/j01101111sh/cfb-poll-share/issues/136
[E5-03]: https://github.com/j01101111sh/cfb-poll-share/issues/137
[E5-04]: https://github.com/j01101111sh/cfb-poll-share/issues/138
[E5-05]: https://github.com/j01101111sh/cfb-poll-share/issues/139
[E5-06]: https://github.com/j01101111sh/cfb-poll-share/issues/140
[E5-07]: https://github.com/j01101111sh/cfb-poll-share/issues/141
[E5-08]: https://github.com/j01101111sh/cfb-poll-share/issues/142
[E5-09]: https://github.com/j01101111sh/cfb-poll-share/issues/143
[E5-10]: https://github.com/j01101111sh/cfb-poll-share/issues/144
[E5-11]: https://github.com/j01101111sh/cfb-poll-share/issues/145
[E5-12]: https://github.com/j01101111sh/cfb-poll-share/issues/146
[E5-13]: https://github.com/j01101111sh/cfb-poll-share/issues/147
[E5-14]: https://github.com/j01101111sh/cfb-poll-share/issues/148
[E5-15]: https://github.com/j01101111sh/cfb-poll-share/issues/149
[E5-16]: https://github.com/j01101111sh/cfb-poll-share/issues/150
[E5-17]: https://github.com/j01101111sh/cfb-poll-share/issues/151
[E5-18]: https://github.com/j01101111sh/cfb-poll-share/issues/268
[E5-19]: https://github.com/j01101111sh/cfb-poll-share/issues/300
[E5-20]: https://github.com/j01101111sh/cfb-poll-share/issues/313
[E5-21]: https://github.com/j01101111sh/cfb-poll-share/issues/341
[E5-24]: https://github.com/j01101111sh/cfb-poll-share/issues/349
[E6]: https://github.com/j01101111sh/cfb-poll-share/issues/96
[E6-01]: https://github.com/j01101111sh/cfb-poll-share/issues/152
[E6-02]: https://github.com/j01101111sh/cfb-poll-share/issues/153
[E6-03]: https://github.com/j01101111sh/cfb-poll-share/issues/154
[E6-04]: https://github.com/j01101111sh/cfb-poll-share/issues/155
[E6-05]: https://github.com/j01101111sh/cfb-poll-share/issues/156
[E6-06]: https://github.com/j01101111sh/cfb-poll-share/issues/157
[E6-07]: https://github.com/j01101111sh/cfb-poll-share/issues/158
[E6-08]: https://github.com/j01101111sh/cfb-poll-share/issues/303
[E6-09]: https://github.com/j01101111sh/cfb-poll-share/issues/304
[E6-10]: https://github.com/j01101111sh/cfb-poll-share/issues/312
[E7]: https://github.com/j01101111sh/cfb-poll-share/issues/97
[E7-01]: https://github.com/j01101111sh/cfb-poll-share/issues/159
[E7-02]: https://github.com/j01101111sh/cfb-poll-share/issues/160
[E7-03]: https://github.com/j01101111sh/cfb-poll-share/issues/161
[E7-04]: https://github.com/j01101111sh/cfb-poll-share/issues/162
[E7-05]: https://github.com/j01101111sh/cfb-poll-share/issues/163
[E7-06]: https://github.com/j01101111sh/cfb-poll-share/issues/164
[E7-07]: https://github.com/j01101111sh/cfb-poll-share/issues/165
[E7-08]: https://github.com/j01101111sh/cfb-poll-share/issues/166
[E7-09]: https://github.com/j01101111sh/cfb-poll-share/issues/167
[E7-10]: https://github.com/j01101111sh/cfb-poll-share/issues/168
[E7-11]: https://github.com/j01101111sh/cfb-poll-share/issues/316
[E8]: https://github.com/j01101111sh/cfb-poll-share/issues/98
[E8-01]: https://github.com/j01101111sh/cfb-poll-share/issues/169
[E8-02]: https://github.com/j01101111sh/cfb-poll-share/issues/170
[E8-03]: https://github.com/j01101111sh/cfb-poll-share/issues/171
[E8-04]: https://github.com/j01101111sh/cfb-poll-share/issues/172
[E8-05]: https://github.com/j01101111sh/cfb-poll-share/issues/173
[E8-06]: https://github.com/j01101111sh/cfb-poll-share/issues/174
[E8-07]: https://github.com/j01101111sh/cfb-poll-share/issues/175
[E8-08]: https://github.com/j01101111sh/cfb-poll-share/issues/176
[E8-09]: https://github.com/j01101111sh/cfb-poll-share/issues/177
[E9]: https://github.com/j01101111sh/cfb-poll-share/issues/99
[E9-01]: https://github.com/j01101111sh/cfb-poll-share/issues/178
[E9-02]: https://github.com/j01101111sh/cfb-poll-share/issues/179
[E9-03]: https://github.com/j01101111sh/cfb-poll-share/issues/180
[E9-04]: https://github.com/j01101111sh/cfb-poll-share/issues/181
[E9-05]: https://github.com/j01101111sh/cfb-poll-share/issues/182
[E9-06]: https://github.com/j01101111sh/cfb-poll-share/issues/183
[E9-07]: https://github.com/j01101111sh/cfb-poll-share/issues/184
[E10]: https://github.com/j01101111sh/cfb-poll-share/issues/100
[E10-01]: https://github.com/j01101111sh/cfb-poll-share/issues/185
[E10-02]: https://github.com/j01101111sh/cfb-poll-share/issues/186
[E10-03]: https://github.com/j01101111sh/cfb-poll-share/issues/187
[E10-04]: https://github.com/j01101111sh/cfb-poll-share/issues/188
[E10-05]: https://github.com/j01101111sh/cfb-poll-share/issues/189
[E11]: https://github.com/j01101111sh/cfb-poll-share/issues/101
[E11-01]: https://github.com/j01101111sh/cfb-poll-share/issues/190
[E11-02]: https://github.com/j01101111sh/cfb-poll-share/issues/191
[E11-03]: https://github.com/j01101111sh/cfb-poll-share/issues/192
[E11-04]: https://github.com/j01101111sh/cfb-poll-share/issues/193
[E11-05]: https://github.com/j01101111sh/cfb-poll-share/issues/194
[E11-06]: https://github.com/j01101111sh/cfb-poll-share/issues/195
[E11-07]: https://github.com/j01101111sh/cfb-poll-share/issues/333
[E11-08]: https://github.com/j01101111sh/cfb-poll-share/issues/342
[E12]: https://github.com/j01101111sh/cfb-poll-share/issues/102
[E12-01]: https://github.com/j01101111sh/cfb-poll-share/issues/196
[E12-02]: https://github.com/j01101111sh/cfb-poll-share/issues/197
[E12-03]: https://github.com/j01101111sh/cfb-poll-share/issues/198
[E12-04]: https://github.com/j01101111sh/cfb-poll-share/issues/199
[E12-05]: https://github.com/j01101111sh/cfb-poll-share/issues/200
[E12-06]: https://github.com/j01101111sh/cfb-poll-share/issues/201
[E12-07]: https://github.com/j01101111sh/cfb-poll-share/issues/315
[E13]: https://github.com/j01101111sh/cfb-poll-share/issues/103
[E14]: https://github.com/j01101111sh/cfb-poll-share/issues/354
[E14-01]: https://github.com/j01101111sh/cfb-poll-share/issues/358
[E14-02]: https://github.com/j01101111sh/cfb-poll-share/issues/361
[E14-03]: https://github.com/j01101111sh/cfb-poll-share/issues/362
[E14-04]: https://github.com/j01101111sh/cfb-poll-share/issues/364
[E14-05]: https://github.com/j01101111sh/cfb-poll-share/issues/365
[E14-06]: https://github.com/j01101111sh/cfb-poll-share/issues/366
[E14-07]: https://github.com/j01101111sh/cfb-poll-share/issues/367
[E14-08]: https://github.com/j01101111sh/cfb-poll-share/issues/372
[E14-09]: https://github.com/j01101111sh/cfb-poll-share/issues/370
[E14-10]: https://github.com/j01101111sh/cfb-poll-share/issues/394
[E14-11]: https://github.com/j01101111sh/cfb-poll-share/issues/395
[E14-12]: https://github.com/j01101111sh/cfb-poll-share/issues/396
[E14-13]: https://github.com/j01101111sh/cfb-poll-share/issues/397
[E14-14]: https://github.com/j01101111sh/cfb-poll-share/issues/398
[E14-15]: https://github.com/j01101111sh/cfb-poll-share/issues/399
[E14-16]: https://github.com/j01101111sh/cfb-poll-share/issues/400
[E14-17]: https://github.com/j01101111sh/cfb-poll-share/issues/401
[E14-18]: https://github.com/j01101111sh/cfb-poll-share/issues/410
[E14-19]: https://github.com/j01101111sh/cfb-poll-share/issues/352
[E14-20]: https://github.com/j01101111sh/cfb-poll-share/issues/438
[E13-01]: https://github.com/j01101111sh/cfb-poll-share/issues/202
[E13-02]: https://github.com/j01101111sh/cfb-poll-share/issues/203
[E13-03]: https://github.com/j01101111sh/cfb-poll-share/issues/204
[E13-04]: https://github.com/j01101111sh/cfb-poll-share/issues/205
[E13-05]: https://github.com/j01101111sh/cfb-poll-share/issues/206
[E13-06]: https://github.com/j01101111sh/cfb-poll-share/issues/207
[E13-07]: https://github.com/j01101111sh/cfb-poll-share/issues/208
[E13-08]: https://github.com/j01101111sh/cfb-poll-share/issues/317
[E13-09]: https://github.com/j01101111sh/cfb-poll-share/issues/318
[E13-10]: https://github.com/j01101111sh/cfb-poll-share/issues/337
