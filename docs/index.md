# CFB Poll Share documentation

[![CI](https://github.com/j01101111sh/cfb-poll-share/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/j01101111sh/cfb-poll-share/actions/workflows/ci.yml)
[![CodeQL](https://github.com/j01101111sh/cfb-poll-share/actions/workflows/codeql.yml/badge.svg?branch=main)](https://github.com/j01101111sh/cfb-poll-share/actions/workflows/codeql.yml)
[![Publish image](https://github.com/j01101111sh/cfb-poll-share/actions/workflows/publish.yml/badge.svg?branch=main)](https://github.com/j01101111sh/cfb-poll-share/actions/workflows/publish.yml)
[![Docs site](https://github.com/j01101111sh/cfb-poll-share/actions/workflows/docs-pages.yml/badge.svg?branch=main)](https://github.com/j01101111sh/cfb-poll-share/actions/workflows/docs-pages.yml)
[![License: MIT](https://img.shields.io/github/license/j01101111sh/cfb-poll-share)](https://github.com/j01101111sh/cfb-poll-share/blob/main/LICENSE)
[![Python 3.14](https://img.shields.io/badge/python-3.14-blue)](https://github.com/j01101111sh/cfb-poll-share/blob/main/pyproject.toml)
[![Container image](https://img.shields.io/badge/ghcr.io-container%20image-2496ed?logo=docker&logoColor=white)](https://github.com/j01101111sh/cfb-poll-share/pkgs/container/cfb-poll-share)

A self-hosted Django app for college football stats: leaderboards, custom weighted rankings, and predictive models that lock before kickoff and are graded against Vegas and the polls. Start with the [user guide](user-guide.md) or the [self-hosting guide](self-hosting.md).

```{toctree}
:caption: Getting started
:maxdepth: 1

user-guide
self-hosting
codespaces
dev-seed
docker
compose
configuration
runtime-settings
base-url
security
csp
accounts
backup
health
logging
error-reporting
site-icons
markdown-text
forum
notifications
webhooks
```

```{toctree}
:caption: Data and syncing
:maxdepth: 1

ingestion
sync-framework
cfbd-client
cfbd-exporter
quota-monitoring
first-sync
backfill
manual-sync
weekly-sync
team-sync
game-sync
game-stats
game-efficiency
player-sync
player-season-stats
team-season-stats
poll-sync
betting-lines
ratings-sync
stat-definitions
data-quality
schedule-changes
operations-dashboard
```

```{toctree}
:caption: Rankings and leaderboards
:maxdepth: 1

model-options
leaderboards
scoring
ranking-builder
ranking-templates
ranking-gallery
ranking-permalinks
ranking-access
ranking-cache
ranking-as-of
manual-rankings
multi-step-rankings
formula-rankings
game-points-rankings
consensus-rankings
group-poll
adjusted-rankings
prior-season-blend
recency-weighting
game-filters
conference-strength
opponent-adjusted
bcs-comparison
ranking-compare
search
team-profile
game-page
favorites
saved-views
player-profile
profile-services
matchup
exports
share-images
```

```{toctree}
:caption: Predictive models
:maxdepth: 1

predictive-models
model-comments
picks
lock-sweep
upcoming-picks
grading-chain
grade-results
baseline-grading
evaluation-metrics
model-scorecard
predictive-leaderboard
weekly-slate
accuracy-chart
game-log
result-summaries
backtests
simulation
season-replay
audit-log
playoff-brackets
season-projection
```

```{toctree}
:caption: Contributing
:maxdepth: 1

definition-of-done
testing
ci
e2e
frontend
migrations
performance
releasing
accessibility-qa
accessibility-hands-on
manual-test-checklist
PLAN
```

```{toctree}
:caption: Architecture decisions
:maxdepth: 1

adr/README
adr/0001-frontend-build-with-vite
adr/0002-static-checks-ruff-ty-django-types
adr/0003-task-backend-and-scheduler
adr/0004-partial-updates-and-charts
adr/0005-data-model-and-stat-storage
adr/0006-composite-to-margin-and-win-probability
adr/0007-lock-window-and-missed-locks
adr/0008-strength-of-schedule-and-record
adr/0009-model-picked-playoff-brackets
adr/0010-documentation-site-with-sphinx
adr/0011-discussion-forum
adr/0012-provisional-probabilities-in-season-projections
adr/0013-opponent-adjusted-stats
adr/0014-notifications
adr/0015-outgoing-webhooks
adr/0016-human-bracket-entries-and-pool
```
