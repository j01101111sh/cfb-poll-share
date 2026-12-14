# Data ingestion flow

How CollegeFootballData (CFBD) data reaches the warehouse. Page requests never
call CFBD: only the worker does, through the single client in
`stats/services/cfbd_client.py`. The design follows
[ADR 0005](adr/0005-data-model-and-stat-storage.md) and the E5 issues in
[`PLAN.md`](PLAN.md).

Status as of 2026-12-09, after epic 5 merged. **Built** means merged to
`main`. **Not built** means designed in the ADR but with no code. Update the
diagram and the table when that changes.

```mermaid
flowchart TD
    subgraph trigger["1. Trigger"]
        SCH["Scheduler role<br/>ScheduleState, SKIP LOCKED"]:::built
        Q["Task queue<br/>django-tasks-db, same transaction"]:::built
        W["Worker role<br/>db_worker"]:::built
        JOBS["Recurring jobs<br/>first_sync every 5 min, weekly_sync hourly,<br/>status_sync every 5 min, snapshot_quota daily"]:::built
        OPS["Staff on /ops/sync/<br/>manual sync, backfill wizard, cancel;<br/>cfbd_backfill command"]:::built
        SCH -->|enqueue| Q -->|claim| W
        JOBS --> SCH
        OPS -->|enqueue| Q
    end

    subgraph orch["2. Orchestrate (sync_orchestrator.run_sync)"]
        ORCH["Advisory lock, one sync at a time<br/>SyncRun ledger, resume from failed resource<br/>budget guard, sync_completed signal"]:::built
        DQ["Data quality checks<br/>after every run, no calls"]:::built
    end

    subgraph syncs["3. Resource syncs (dependency order)"]
        TEAMS["teams"]:::built
        GAMES["games<br/>essential, runs when paused"]:::built
        PLAYERS["players"]:::built
        TSS["team_season_stats"]:::built
        PSS["player_season_stats"]:::built
        GS["game_stats"]:::built
        GA["game_advanced<br/>off by default, 1 call a game"]:::built
        POLLS["polls"]:::built
        RATINGS["ratings"]:::built
        LINES["lines"]:::built
        TEAMS --> GAMES
        TEAMS --> PLAYERS
        TEAMS --> TSS
        PLAYERS --> PSS
        GAMES --> POLLS
        GAMES --> RATINGS
        GAMES --> LINES
        GAMES --> GS
        PLAYERS --> GS
        GS --> GA
    end

    subgraph client["4. CFBD client (stats/services/cfbd_client.py)"]
        QUOTA["Quota check"]:::built
        HTTP["HTTP attempt<br/>bearer key, retry 5xx"]:::built
        API[("CFBD API<br/>1,000 calls a month")]:::ext
        QS["CfbdQuotaState"]:::built
        LOG["ApiCallLog<br/>one row per attempt"]:::built
        SNAP["QuotaSnapshot<br/>/info, reconciled with the ledger"]:::built
        RAW["RawResponse + RawBody<br/>gzip body, sha256 dedupe"]:::built
        QUOTA --> HTTP
        HTTP -->|GET| API
        API -->|JSON, 429, 5xx| HTTP
        QUOTA --- QS
        HTTP --> LOG
        HTTP -.->|ok body| RAW
    end

    subgraph wh["5. Warehouse"]
        DIFF["diff_upsert helper<br/>changed rows only"]:::built
        REF["Reference data<br/>Season, Conference, Team, TeamSeason,<br/>Player, PlayerSeason, Game, KickoffChange"]:::built
        FACTS["Fact tables<br/>TeamSeasonStat, PlayerSeasonStat,<br/>TeamGameStat, PlayerGameStat"]:::built
        SD["StatDefinition<br/>seeded at start"]:::built
        PO["Poll and PollEntry<br/>first_seen_at, available_from"]:::built
        TR["TeamRating<br/>write-once weekly snapshots"]:::built
        BL["BettingLine<br/>append-only"]:::built
        DIFF --> REF
        DIFF --> FACTS
        SD --> FACTS
        DIFF --> PO
        DIFF --> BL
    end

    W --> ORCH
    ORCH --> TEAMS
    GUARD{{"Budget guard<br/>80% warn, 95% pause"}}:::built
    ORCH --- GUARD
    TEAMS -.->|get| QUOTA
    GUARD -.- SNAP
    HTTP -.->|parsed JSON| DIFF
    ORCH --> DQ

    classDef built fill:#d7efe7,stroke:#1f7a5c,color:#111
    classDef planned fill:#fff,stroke:#b45309,stroke-dasharray:5 4,color:#111
    classDef ext fill:#e8e8ee,stroke:#555,color:#111
```

## Built and not built

| Piece | Status | Source |
| --- | --- | --- |
| Scheduler, task queue, worker, stale-task recovery | Built | E1-07 |
| CFBD client: quota check, retries, 429 handling | Built | E5-02, [`cfbd-client.md`](cfbd-client.md) |
| `ApiCallLog`, `CfbdQuotaState` | Built | E5-02 |
| `StatDefinition` and startup seed | Built | E5-03, [`stat-definitions.md`](stat-definitions.md) |
| `SyncRun`, orchestrator, advisory lock, `sync_completed` | Built | E5-12, [`sync-framework.md`](sync-framework.md) |
| `diff_upsert` helper, teams, conferences, `TeamSeason` | Built | E5-04, [`team-sync.md`](team-sync.md) |
| Games, kickoff changes, status | Built | E5-05, [`game-sync.md`](game-sync.md) |
| Players and rosters | Built | E5-06, [`player-sync.md`](player-sync.md) |
| Team season stats | Built | E5-07, [`team-season-stats.md`](team-season-stats.md) |
| Game-level team and player stats | Built | E5-08, [`game-stats.md`](game-stats.md) |
| Player season stats | Built | E5-09, [`player-season-stats.md`](player-season-stats.md) |
| Polls with `first_seen_at` and `available_from` | Built | E5-10, [`poll-sync.md`](poll-sync.md) |
| Computer ratings (SP+, FPI, SRS, Elo) for comparison | Built | E14-13, [`ratings-sync.md`](ratings-sync.md) |
| Append-only betting lines and spread sign check | Built | E5-11, [`betting-lines.md`](betting-lines.md) |
| First sync and current season | Built | E5-13, [`first-sync.md`](first-sync.md) |
| Weekly and game-day status syncs | Built | E5-14, [`weekly-sync.md`](weekly-sync.md) |
| Opt-in backfill with a call estimate | Built | E5-15, [`backfill.md`](backfill.md) |
| `QuotaSnapshot` and budget guard | Built | E5-16, [`quota-monitoring.md`](quota-monitoring.md) |
| Data quality checks | Built | E5-17, [`data-quality.md`](data-quality.md) |
| Manual sync and backfill wizard on `/ops/sync/` | Built | E12-03, [`manual-sync.md`](manual-sync.md) |
| `RawResponse` gzip archive deduped by sha256, retention, re-derive | Built | E5-19, [`cfbd-client.md`](cfbd-client.md#raw-response-archive) |
| Dev seed from CFBD web exporter CSVs (`seed_dev_data --from-csv`), 0 calls | Built | E14-19, [`cfbd-exporter.md`](cfbd-exporter.md) |

## Rules the flow depends on

- **Quota.** A 429 is never retried. It is stored in the database so a
  restart cannot resume calling. Past 95% of the limit only the games resource
  runs, which keeps a reserve for locking and grading.
- **Diff before write.** A blind upsert rewrote every unchanged row in the ADR
  0005 prototype, so an unchanged resync writes nothing.
- **Polls.** `first_seen_at` is when our sync first stored the poll, and live
  baselines must use it. `available_from` is the earliest kickoff of the week
  and is for backfills only.
- **Lines.** A new `BettingLine` row is written only when a number changed. A
  row whose `spread` disagrees with CFBD's `formattedSpread` is not stored and
  fails the run.
- **No lookahead.** Season stats are latest-value snapshots, so predictive
  models (E8) must not use them for picks. Game stats must be filtered on
  `Game.start_date`.
- **Derived stats** are computed from stored season values at read time, not
  stored as rows as ADR 0005 first proposed.
- **Unverified.** Live CFBD response shapes are not confirmed against a
  recorded response in every resource doc. See each doc's notes.
