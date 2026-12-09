# Changelog

All notable changes to this project are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/). How a release is cut is in
[docs/releasing.md](docs/releasing.md).

## [Unreleased]

## [1.0.0] - Unreleased

First release. The date is filled in when the `v1.0.0` tag is pushed.

### Added
- Team and player stat leaderboards with filters, per-stat sort direction,
  minimum sample sizes and shareable URLs, built for 360 px screens.
- Custom weighted ranking builder with Z-score and percentile normalisation,
  templates, double-counting warnings, a live preview and comparison with the
  AP, Coaches and CFP polls and with computer ratings (SP+, FPI, SRS, Elo).
- More ranking types: manual, formula, game-points, consensus,
  human-adjusted and as-of-week. Strength of record, conference strength and a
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

[Unreleased]: https://github.com/j01101111sh/cfb-poll-share/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/j01101111sh/cfb-poll-share/releases/tag/v1.0.0
