# Architecture decision records

Each ADR records one decision that later work must follow. Read the relevant
ADR before working in its area. `type:spike` issues produce an ADR as their
output.

## Writing an ADR

1. Copy [`0000-template.md`](0000-template.md) to
   `NNNN-short-slug.md`, using the next free number.
2. Fill it in and set its status to `Proposed`.
3. Add a row to the index below in the same PR.
4. Set the status to `Accepted` when the PR merges.

ADRs are not edited after they are accepted, apart from their status. To
change a decision, write a new ADR, mark the old one
`Superseded by NNNN` and update both rows in the index.

## Index

| ADR | Title | Status | Issue |
| --- | --- | --- | --- |
| [0000](0000-template.md) | Template | n/a | #115 |
| [0001](0001-frontend-build-with-vite.md) | Build the frontend with Vite | Accepted | #111 |
| [0002](0002-static-checks-ruff-ty-django-types.md) | Static checks with ruff, strict ty and django-types | Accepted | #106 |
| [0003](0003-task-backend-and-scheduler.md) | Task backend: django-tasks-db, with an in-house scheduler | Accepted | #109 |
| [0004](0004-partial-updates-and-charts.md) | Partial page updates with htmx 4, charts with Chart.js | Accepted | #113 |
| [0005](0005-data-model-and-stat-storage.md) | Warehouse data model, narrow stat tables and diffed upserts | Accepted | #135 |
| [0006](0006-composite-to-margin-and-win-probability.md) | Composite scores to predicted margins and win probabilities | Accepted | #169 |
| [0007](0007-lock-window-and-missed-locks.md) | Lock window, games with no kickoff time, and missed locks | Accepted | #173 |
| [0008](0008-strength-of-schedule-and-record.md) | Strength of schedule and strength of record | Accepted | #366 |
| [0009](0009-model-picked-playoff-brackets.md) | Model-picked playoff brackets | Accepted | #465 |
| [0010](0010-documentation-site-with-sphinx.md) | Documentation site with Sphinx and MyST | Accepted | #472 |
| [0011](0011-discussion-forum.md) | Discussion forum | Accepted | #479 |
| [0012](0012-provisional-probabilities-in-season-projections.md) | Provisional probabilities in season projections | Accepted | #502 |
| [0013](0013-opponent-adjusted-stats.md) | Opponent-adjusted stats | Superseded by 0017 | #501 |
| [0014](0014-notifications.md) | In-app notifications | Accepted | #545 |
| [0015](0015-outgoing-webhooks.md) | Outgoing webhooks | Accepted | #499 |
| [0016](0016-human-bracket-entries-and-pool.md) | Human bracket entries and a bracket pool | Accepted | #503 |
| [0017](0017-tunable-opponent-adjustment.md) | Tunable opponent adjustment | Accepted | #869 |
| [0018](0018-squashed-upstream-migrations.md) | One squashed migration per app, upstream apps included | Accepted | #895 |
