# CFBD Ranker

[![CI](https://github.com/j01101111sh/cfb-poll-share/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/j01101111sh/cfb-poll-share/actions/workflows/ci.yml)
[![CodeQL](https://github.com/j01101111sh/cfb-poll-share/actions/workflows/codeql.yml/badge.svg?branch=main)](https://github.com/j01101111sh/cfb-poll-share/actions/workflows/codeql.yml)
[![Publish image](https://github.com/j01101111sh/cfb-poll-share/actions/workflows/publish.yml/badge.svg?branch=main)](https://github.com/j01101111sh/cfb-poll-share/actions/workflows/publish.yml)
[![Docs site](https://github.com/j01101111sh/cfb-poll-share/actions/workflows/docs-pages.yml/badge.svg?branch=main)](https://j01101111sh.github.io/cfb-poll-share/)
[![License: MIT](https://img.shields.io/github/license/j01101111sh/cfb-poll-share)](LICENSE)
[![Python 3.14](https://img.shields.io/badge/python-3.14-blue)](pyproject.toml)
[![Container image](https://img.shields.io/badge/ghcr.io-container%20image-2496ed?logo=docker&logoColor=white)](https://github.com/j01101111sh/cfb-poll-share/pkgs/container/cfb-poll-share)

> **Status: M0 to M5 are feature complete, and the docs, end-to-end tests and accessibility pass have landed.** Everything described under "Features" works on main today. A handful of backlog features (E14) are still in progress, and the 0.1 release is being prepared ([release process](docs/releasing.md)). Work is tracked as GitHub issues (epics E1–E14).

**Documentation:** <https://j01101111sh.github.io/cfb-poll-share/>

CFBD Ranker is a self-hosted web app for college football stats. You run it with Docker on your own machine, invite your friends, and then:

- browse team and player stat leaderboards
- build your own weighted team rankings and compare them with the AP, Coaches and CFP polls
- turn a ranking into a predictive model, which makes picks that lock before kickoff and get graded against Vegas and the polls

All data comes from the [CollegeFootballData (CFBD) API](https://collegefootballdata.com) and is stored in a local PostgreSQL database. Pages never call the API directly, and the default settings stay within CFBD's free tier.

"CFBD Ranker" is a working title.

## Screenshots

These show some of the pages that exist today, filled with made-up demo data (no real CFBD data). Each also works at 360 px wide; see the phone screenshots in the [docs](docs/images/README.md).

| Team leaderboard | Player leaderboard |
| --- | --- |
| ![Team leaderboard](docs/images/leaderboards-desktop.png) | ![Player leaderboard](docs/images/player-leaderboards-desktop.png) |
| **Ranking builder** | **Ranking results vs the polls** |
| ![Ranking builder](docs/images/ranking-builder-desktop.png) | ![Ranking results](docs/images/ranking-results-desktop.png) |
| **Rankings gallery** | **Operations dashboard** |
| ![Rankings gallery](docs/images/ranking-gallery-desktop.png) | ![Operations dashboard](docs/images/ops-dashboard-desktop.png) |

## Features

### Stat leaderboards
- Team and player leaderboards you can sort and page through, grouped into offense, defense, special teams, efficiency and scoring
- Filters for season, conference, division (FBS/FCS), position and a minimum sample size, so a player with three carries can't top a per-carry leaderboard
- The default sort direction follows each stat: higher is better for yards per play, lower is better for turnovers
- Every filter and sort is stored in the URL, so you can share any view as a link
- Built for phones: the rank and name columns stay fixed while the rest scrolls, secondary columns fold into an expandable drawer, and every control is at least 44×44 px

### Custom ranking builder
- Choose any mix of stats, give each a weight, and rank teams across FBS, FBS plus FCS, or a single conference
- Stats on different scales are made comparable with Z-scores or percentile ranks. Lower-is-better stats are inverted automatically before weighting.
- Starter templates such as *Balanced efficiency*, *Offense first* and *Defense first*
- Warnings when a ranking counts the same thing twice: duplicate stats, stats from the same family, highly correlated pairs, stats that cancel each other out, or stats missing for many teams
- A live top-25 preview while you adjust weights
- A results page that breaks down each team's score by stat and shows how far it sits above or below the AP, Coaches and CFP polls, and beside SP+, FPI, SRS and Elo when ratings are synced
- Visibility settings: *public* (listed for everyone on the instance) or *link only* (unlisted, opened only by permalink)
- Permanent share links, plus a gallery of public rankings that others can copy and build on
- Other ways to build a ranking, all of which share, fork and export like any other:
  - **Hand-ordered** rankings you drag into order yourself
  - **Formula** rankings that score teams with an algebraic formula over stats, such as `(points_per_game - points_allowed_per_game) + 0.5 * strength_of_schedule`
  - **Game-points** rankings that award points per game for rules you write (a win over a ranked team, a road win) and rank by average or total
  - **Consensus** rankings that merge polls, your rankings and computer ratings into one top 25
  - **Human-adjusted** rankings: start from any ranking and move teams by hand, keeping the original untouched
  - **As-of-week** rankings that use only the games played up to that week
- Computer ratings (SP+, FPI, SRS, Elo) next to the polls, and a strength of record measure that rates opponents with SP+
- Conference strength, measured by how each league does outside its own conference
- A BCS-style comparison at `/rankings/bcs/` that sets the old formula's shape beside your ranking and the final AP poll. It is not the official BCS standings.
- Only a ranking's owner can edit it or classify it as predictive

### Predictive models and forward tracking

These are built: models, locking, grading, baselines, the model scorecard and accuracy chart, the graded game log, upcoming picks and the model leaderboard.

- Turn any ranking into a predictive model with a home-field advantage in points. The advantage is dropped for neutral-site games.
- Each model predicts a winner, a margin and a win probability for every game
- **No hindsight:** a scheduled job locks every pick before kickoff, along with the betting line and poll ranks known at that moment. A pick can never be created or changed after kickoff.
- **Models can't be edited once they start:** after a model's first pick locks, its recipe is frozen. Changing it creates a new version (v2, v3 and so on), and the old version keeps its record.
- Picks are graded automatically after each data sync, and regraded if a final score is corrected
- Cancelled and postponed games are handled, and every lock, void and regrade is recorded in an audit log that can't be edited

### Evaluation and leaderboards for models
- **Metrics:**
  - straight-up accuracy
  - straight-up accuracy in close games (Vegas spread of 7 points or fewer)
  - record when disagreeing with Vegas
  - optional calibration scores (Brier score, log loss, margin error)
- **Baselines:** every model is measured against the Vegas favorite and against picking the higher-ranked AP or CFP team, using only the games both picked, so the comparison is fair
- **Model page:** summary numbers next to each baseline, the upcoming locked picks, and a log of every graded game. A chart under the scorecard shows cumulative accuracy by week for the model, the Vegas favorite and the AP favorite.
- **Model leaderboard:** grouped by owner and ranked against matched baselines, with a minimum number of graded games to qualify. The minimum is lower on small friends-only instances and higher on public ones.
- Optional backtests on past seasons (`manage.py backtest_model`), kept separate from forward results and never counted on the leaderboard
- A season replay harness that locks and grades a past season to check the whole pipeline

### Profiles, matchups and exports
- Team and player profile pages with percentile bars, game logs, home/away and conference splits, and weekly trend charts
- A side-by-side comparison of any two teams at `/matchup/`, with an optional projection from one of your models
- CSV and JSON exports of leaderboards, rankings and game logs, streamed so large exports don't load into memory
- Export a ranking to Excel, or as a Markdown table ready to paste into a Reddit post
- Search for teams and players, and a home page that shows what's current

### Accounts and sharing
- Three registration modes: invite only (the default), open, or disabled
- Hosts create single-use or multi-use invite links that can expire or be revoked
- On a fresh install the host claims the admin account, either from environment variables or from a one-time setup screen
- Nothing depends on email, so no mail server is needed

### Running your own instance
- One `docker compose up -d` starts everything. On startup the container waits for the database, runs migrations and loads its reference data with no manual steps.
- Images are published to GitHub Container Registry for `linux/amd64` and `linux/arm64`, so it runs on a regular PC, a Raspberry Pi or an Apple Silicon Mac
- Works on localhost, on a home network, over Tailscale, or behind Caddy, nginx or Traefik. You set one `APP_BASE_URL` variable and the security settings follow from it.
- **Protecting the free tier:**
  - by default only the current season syncs
  - in-season updates run weekly, scheduled to use under 60% of the monthly limit
  - pulling past seasons is optional and shows how many API calls it will cost before it runs
  - an admin dashboard tracks the API calls you have left
- **Operations dashboard** at `/ops/` (staff only): API usage, sync history, background worker health, data-quality warnings, a manual sync and backfill wizard, and the pick lock sweep
- Optional daily database backups, and error reporting only if you turn it on
- Guides for [self-hosting](docs/self-hosting.md) and for [members](docs/user-guide.md), an end-to-end browser test suite that runs in CI at desktop and phone widths, and an accessibility pass ([details](docs/accessibility-qa.md))
- A [Codespaces and dev container guide](docs/codespaces.md), plus `cfbseed` to fill a dev database from recorded CFBD data without using API calls

### Still in progress
- More E14 backlog items, such as grading the BCS comparison and the 24-team playoff format (see #354)
- Hands-on accessibility checks on real phones and screen readers ([steps](docs/accessibility-hands-on.md))
- The 0.1 release itself: the changelog and release process are ready, and the tag is Josh's to push. 1.0 follows after the manual test run (#590) and the real-device accessibility checks

## Setup

The published image is not tagged as 0.1.0 yet, so treat this as the intended setup. It is roughly:

```bash
# Get compose.yaml from the release, then:
echo "APP_BASE_URL=http://localhost:8000" > .env
echo "CFBD_API_KEY=your-key-here" >> .env   # optional; you can also add it later in the admin
docker compose up -d
```

Open `http://localhost:8000`, claim the admin account, and the first sync starts. You can get a free API key from [collegefootballdata.com](https://collegefootballdata.com).

## Tech stack

| Area | Choice |
| --- | --- |
| Backend | Python 3.14, Django 6.1 (template partials, built-in CSP, Tasks framework) |
| Data | PostgreSQL, Redis |
| Frontend | TypeScript 7.0 and Tailwind CSS, compiled into the image at build time |
| Tooling | uv, ruff, ty (strict), pytest-django, Playwright for end-to-end tests |
| Distribution | Multi-stage Docker image on GHCR, one image for the web, worker and scheduler roles |

## Roadmap

| Milestone | What it delivers | Status |
| --- | --- | --- |
| M0 Foundation | Repo, CI, Docker image, configuration, security, user model | Done |
| M1 Data | CFBD sync, API usage tracking, accounts and invites | Done |
| M2 Leaderboards | Team and player leaderboards, including on mobile | Done |
| M3 Rankings | Ranking builder, poll comparisons, sharing | Done |
| M4 Predictions | Models, pre-kickoff locking, grading, scorecards, model leaderboard | Done |
| M5 Analytics & ops | Profiles, comparison tool, exports, admin dashboard, backups | Done |
| M6 v0.1 | Docs, end-to-end and accessibility testing, first release | Docs and tests done; release prepared, tag pending |

Epic status: E1 to E13 are done apart from the release issue (#208), which is prepared and waits for the tag. E14 is the backlog and never closes.

The full plan, with dependencies and issue order, is in [`docs/PLAN.md`](docs/PLAN.md). Acceptance criteria live in each issue.

## Contributing

Each change addresses one issue in one PR, and must meet the [Definition of Done](docs/definition-of-done.md): tests, strict type checks, docstrings and no network calls in tests. Design decisions are recorded in [`docs/adr/`](docs/adr/). Contributor notes for AI-assisted work are in [`CLAUDE.md`](CLAUDE.md). The TypeScript and Tailwind build is described in [`docs/frontend.md`](docs/frontend.md), and the CI jobs and required checks in [`docs/ci.md`](docs/ci.md). Choosing `APP_BASE_URL` for a LAN, Tailscale or a reverse proxy is covered in [`docs/base-url.md`](docs/base-url.md), and the security settings, expected `check --deploy` messages and dependency audit in [`docs/security.md`](docs/security.md). Every setting, with its type, default and description, is listed in the generated [`docs/configuration.md`](docs/configuration.md), and the ones the host can change in the admin are explained in [`docs/runtime-settings.md`](docs/runtime-settings.md). How CFBD data reaches the warehouse, and which parts exist yet, is in [`docs/ingestion.md`](docs/ingestion.md). Migration policy and the dev database reset are in [`docs/migrations.md`](docs/migrations.md). Setting up a GitHub Codespace for testing is in [`docs/codespaces.md`](docs/codespaces.md), and seeding a dev database is in [`docs/dev-seed.md`](docs/dev-seed.md). New members should start with the [user guide](docs/user-guide.md). Running your own copy, from first start to upgrades, is covered in the [self-hosting guide](docs/self-hosting.md). Every feature has its own page in [`docs/`](docs/).

## Acknowledgements

Data is provided by [CollegeFootballData.com](https://collegefootballdata.com). This project is not affiliated with CFBD, the AP, the Coaches Poll or the College Football Playoff.
