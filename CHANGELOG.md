# Changelog

All notable changes to this project are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/). How a release is cut is in
[docs/releasing.md](docs/releasing.md).

## [Unreleased]

### Added
- N+1 queries fail the tests, and a development server warns about them in pages
  and tasks (django-zeal); see [docs/n-plus-one.md](docs/n-plus-one.md) (#885).
- django-debug-toolbar on pages of a development server, turned off with
  `DEBUG_TOOLBAR=false`; see [docs/debug-toolbar.md](docs/debug-toolbar.md) (#884).
- Delete all notifications at once, or only the ones the current filter shows,
  after a confirm step, and tell staff alerts from member alerts with a label
  and a filter (#847).
- Live team search on the team leaderboard: typing filters the list without a page
  reload, and the search is part of the URL and the exports (#834).

### Changed
- The model page is split into Overview, Picks, Recipe, Versions and Activity
  tabs, with the headline scorecard numbers first (#855).
- The weighted ranking builder is four steps (Basics, Stats, Games & timing,
  Review) with a share bar, a one-line preview and a bar that always has Save
  (#842).
- Every app's migration history, including Django's and the task queue's, is
  squashed into one `0001_initial`, with the same schema. A database created by
  0.1.0 or by an earlier `main` must be reset (drop the
  volumes with `docker compose down -v`) and start again. See
  [docs/migrations.md](docs/migrations.md).

### Fixed
- The webhooks and data quality pages, backfill progress and the stat availability
  check no longer run a query for every row, season or stat (#890).

## [0.1.0] - 2026-12-18

First release: a preview for early adopters. 1.0.0 follows after the manual
test run and the real-device accessibility checks.

### Added
- Download a ranking's recipe as JSON and import one by upload or paste, with
  strict validation that names every unknown stat (weighted, formula, game
  points and multi-step rankings).
- Shareable images of a ranking's top 10 or 25, a model scorecard and a
  playoff bracket, as SVG with a PNG download made in the browser.
- Team and player stat leaderboards with filters, per-stat sort direction,
  minimum sample sizes and shareable URLs, built for 360 px screens.
- Custom weighted ranking builder with Z-score and percentile normalization,
  templates, double-counting warnings, a live preview and comparison with the
  AP, Coaches and CFP polls and with computer ratings (SP+, FPI, SRS, Elo).
- More ranking types: manual, formula, game-points, consensus,
  human-adjusted, as-of-week and multi-step (staged) rankings, plus blending
  of prior-season stats. Strength of record, conference strength and a
  read-only BCS-style comparison.
- Public and link-only visibility, permalinks, a rankings gallery and copying
  of public rankings.
- Predictive models: picks lock before kickoff with the line and poll ranks
  known at that moment, models freeze after their first lock and edits fork a
  new version, automatic grading and regrading, and an immutable audit log.
- Evaluation: straight-up, close-game and against-Vegas records, optional
  calibration scores, baselines (Vegas favorite, AP and CFP favorite), model
  scorecard, accuracy chart, graded game log, upcoming picks, model
  leaderboard, backtests and a season replay harness.
- Playoff brackets (12-team format).
- `cfbseed` to fill a dev database from recorded CFBD data, and a CSV seed
  from a CFBD web exporter download.
- Team and player profiles, a two-team matchup page, search and a home page.
- CSV, JSON, Excel and Reddit Markdown exports.
- Accounts with invite-only (default), open or disabled registration, invite
  links, first-admin setup and no dependency on email.
- CollegeFootballData sync framework with quota tracking, a manual sync and
  backfill wizard, raw response archive, data-quality warnings, an operations
  dashboard at `/ops/` and a pick lock sweep.
- Docker image for `linux/amd64` and `linux/arm64` on GHCR, Compose stack with
  web, worker and scheduler roles, optional daily backups, optional error
  reporting, and guides for self-hosting, members and Codespaces.
- End-to-end browser tests at desktop and phone widths, and an accessibility
  pass.

### Upgrade notes
- Nothing to migrate from: this is the first release. Migrations are
  append-only from here on, and downgrades are unsupported (see
  [UPGRADING.md](UPGRADING.md)).

[Unreleased]: https://github.com/j01101111sh/cfb-poll-share/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/j01101111sh/cfb-poll-share/releases/tag/v0.1.0
