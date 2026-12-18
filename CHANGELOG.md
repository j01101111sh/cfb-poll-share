# Changelog

All notable changes to this project are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/). How a release is cut is in
[docs/releasing.md](docs/releasing.md).

## [Unreleased]

First release, 0.1.0: a preview for early adopters. The release PR renames
this heading to `## [0.1.0] - YYYY-MM-DD`. 1.0.0 follows after the manual test
run and the real-device accessibility checks.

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

<!-- The release PR adds the [0.1.0] and [Unreleased] compare links once the
tag exists; until then they would 404. -->
