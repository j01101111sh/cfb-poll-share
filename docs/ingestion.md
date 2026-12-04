# Data ingestion flow

How CollegeFootballData (CFBD) data reaches the warehouse. Page requests never
call CFBD: only the worker does, through the single client in
`stats/services/cfbd_client.py`. The design follows
[ADR 0005](adr/0005-data-model-and-stat-storage.md) and the E5 issues in
[`PLAN.md`](PLAN.md).

Status as of 2026-12-04. **Built** means merged to `main`. **Planned** means
the issue is open and the box follows ADR 0005. Update the diagram and the
table when an issue lands.

```mermaid
flowchart TD
    subgraph trigger["1. Trigger"]
        SCH["Scheduler role<br/>ScheduleState, SKIP LOCKED"]:::built
        Q["Task queue<br/>django-tasks-db, same transaction"]:::built
        W["Worker role<br/>db_worker"]:::built
        TRG["Sync triggers<br/>E5-13 first sync, E5-14 weekly,<br/>E5-15 backfill, E12-03 manual"]:::planned
        TRG -.-> SCH
        SCH -->|enqueue| Q -->|claim| W
    end

    subgraph orch["2. Orchestrate"]
        ORCH["Sync orchestrator and SyncRun<br/>E5-12: advisory lock, dependency order,<br/>resume, emits sync_completed"]:::planned
    end

    subgraph syncs["3. Resource syncs"]
        TEAMS["E5-04 Teams and conferences"]:::planned
        GAMES["E5-05 Games"]:::built
        PLAYERS["E5-06 Players"]:::built
        STATS["E5-07 to E5-09 Stats"]:::planned
        POLLS["E5-10 Polls"]:::built
        LINES["E5-11 Betting lines"]:::built
        TEAMS --> GAMES --> PLAYERS
        GAMES --> POLLS
        GAMES --> LINES
        PLAYERS --> STATS
    end

    subgraph client["4. CFBD client (stats/services/cfbd_client.py)"]
        GUARD["Budget guard<br/>E5-16"]:::planned
        QUOTA["Quota check"]:::built
        HTTP["HTTP attempt<br/>bearer key, retry 5xx"]:::built
        API[("CFBD API<br/>1,000 calls a month")]:::ext
        QS["CfbdQuotaState"]:::built
        LOG["ApiCallLog<br/>one row per attempt"]:::built
        RAW["RawResponse<br/>gzip body, sha256 dedupe"]:::planned
        SNAP["QuotaSnapshot<br/>E5-16, /info"]:::planned
        GUARD -.-> QUOTA --> HTTP
        HTTP -->|GET| API
        API -->|JSON, 429, 5xx| HTTP
        QUOTA --- QS
        HTTP --> LOG
        HTTP -.->|ok body| RAW
        GUARD -.- SNAP
    end

    subgraph wh["5. Warehouse"]
        DIFF["Diff-then-upsert helper<br/>changed rows only"]:::planned
        FACTS["Fact tables<br/>TeamSeasonStat, TeamGameStat,<br/>PlayerSeasonStat, PlayerGameStat"]:::planned
        SD["StatDefinition<br/>seeded at start"]:::built
        REF["Reference data<br/>Season, Team, TeamSeason,<br/>Player, Game"]:::planned
        PO["Poll and PollEntry<br/>first_seen_at, available_from"]:::built
        BL["BettingLine<br/>append-only"]:::built
        DIFF --> FACTS
        SD --> FACTS
        DIFF --> REF
        DIFF --> PO
        DIFF --> BL
    end

    W -.-> ORCH -.-> TEAMS
    TEAMS -.->|get| GUARD
    HTTP -.->|parsed JSON| DIFF

    classDef built fill:#d7efe7,stroke:#1f7a5c,color:#111
    classDef planned fill:#fff,stroke:#b45309,stroke-dasharray:5 4,color:#111
    classDef ext fill:#e8e8ee,stroke:#555,color:#111
```

## Built and planned

| Piece | Status | Source |
| --- | --- | --- |
| Scheduler, task queue, worker, stale-task recovery | Built | E1-07. No sync is in `RECURRING_JOBS` yet. |
| CFBD client: quota check, retries, 429 handling | Built | E5-02, [`cfbd-client.md`](cfbd-client.md) |
| `ApiCallLog`, `CfbdQuotaState` | Built | E5-02. `sync_run_id` is a plain number until `SyncRun` exists. |
| `StatDefinition` and startup seed | Built | E5-03, [`stat-definitions.md`](stat-definitions.md) |
| `SyncRun`, orchestrator, advisory lock | Planned | E5-12 |
| `RawResponse` archive and retention | Planned | Designed in ADR 0005, owned by E5-12 |
| Diff-then-upsert helper, teams, `TeamSeason` | Planned | E5-04 |
| Games, kickoff changes | Built | E5-05, [`game-sync.md`](game-sync.md) |
| Players and season rosters | Built | E5-06, [`player-sync.md`](player-sync.md) |
| Team season stats into `TeamSeasonStat` | Built | E5-07 |
| Game-level team and player stats | Built | E5-08, [`game-stats.md`](game-stats.md) |
| Player season stats into `PlayerSeasonStat` | Planned | E5-09 |
| Polls | Built | E5-10, [`poll-sync.md`](poll-sync.md) |
| Betting lines | Built | E5-11, [`betting-lines.md`](betting-lines.md). Sign convention still unverified against a live recording. |
| First sync | Built | E5-13, [`first-sync.md`](first-sync.md) |
| Weekly in-season schedule | Built | E5-14, [`weekly-sync.md`](weekly-sync.md) |
| Historical backfill | Built | E5-15, [`backfill.md`](backfill.md) |
| Post-sync data quality checks | Built | E5-17, [`data-quality.md`](data-quality.md) |
| Budget guard and `/info` reconciliation | Planned | E5-16 |

## Rules the flow depends on

- **Quota.** A 429 is never retried. It is stored in the database so a
  restart cannot resume calling.
- **Diff before write.** A blind upsert rewrote every unchanged row in the ADR
  0005 prototype, so an unchanged resync must write nothing.
- **Polls.** `first_seen_at` is when our sync first stored the poll, and live
  baselines must use it. `available_from` is the earliest kickoff of the week
  and is for backfills only.
- **Lines.** A new `BettingLine` row is written only when the spread, total or
  moneyline changed. The spread sign and the live CFBD response shapes are
  unverified until someone records a real `/lines` response; see
  [`betting-lines.md`](betting-lines.md) for what to record.
- **No lookahead.** Season stats are latest-value snapshots, so predictive
  models (E8) must not use them for picks.
