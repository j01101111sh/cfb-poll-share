# Per-game efficiency stats

Efficiency stats (PPA, success rate, explosiveness, havoc) come from CFBD's
`/stats/season/advanced`, which gives one value per team and season. That cannot
be filtered by game, so a ranking with a game filter (FBS-only, last N), an
as-of week or recency weighting could not use them. This optional sync loads the
same numbers **per game** so those rankings can.

It is **off by default** because it costs one CFBD call per game. Turn it on with
`FEATURE_GAME_EFFICIENCY=true` or in the admin (*Core → Site settings*); see
[Runtime settings](runtime-settings.md).

Code: `stats/services/game_efficiency.py` (parsing and the rate formulas),
`stats/services/sync_game_advanced.py` (the `game_advanced` resource, after
`game_stats`). No migration: the counts are new `StatDefinition` rows in the seed
file and ordinary `TeamGameStat` rows.

## What is stored

A rate cannot be added across games, so the sync stores the **counts** and the
rate is worked out from the summed counts, like yards per play.

| Counts (offense, with a `def_` twin for what the defense faced) | Rate it feeds |
| --- | --- |
| `team.off_plays` | the divisor of every rate below |
| `team.off_total_ppa` | `team.off_ppa` (total PPA / plays) |
| `team.off_successful_plays` | `team.off_success_rate` |
| `team.off_successful_ppa` | `team.off_explosiveness` (PPA on successful plays / successful plays) |
| `team.off_havoc_events`, `_front_seven_events`, `_db_events` | `team.off_havoc_total`, `_front_seven`, `_db` |

A team's `def_` counts are its opponent's offensive numbers in the same game, so
every game stores both sides for both teams. Net stats (`team.net_ppa`,
`net_success_rate`, `net_explosiveness`, `net_havoc*`) follow from the rates.
`team.yards_per_play` also becomes available once plays are stored.

The rate of a window or a week is the sum of its counts divided by the sum of
its plays, so a game with more plays weighs more. With recency weighting each
game's counts are weighted before they are summed.

**Left out:** rushing and passing splits, standard and passing downs, stuff rate
and power success. The endpoint gives no rushing play count to divide by, and
the splits would triple the rows for little gain. They stay season-only.

## When the stats are available

An efficiency stat is usable under a game filter (and in as-of rankings and
models) **when some game has its counts stored**, not when the switch is on. The
switch only starts or stops the sync, so turning it off later does not change a
ranking or a locked model: what is stored keeps working. Before any counts are
loaded, behaviour is exactly as before (the stat is listed as unavailable).

Coverage is FBS-versus-FBS games only (below). A team's rate is built from the
games that have counts, so a window that includes an FCS game uses its
efficiency counts from the other games. Check the "games counted" figure on the
ranking page when comparing teams with different schedules.

## CFBD calls (quota-impact)

One `/game/box/advanced` call per game, and **nothing while the switch is off**.

- Only completed games between two FBS teams, about 700 a season (FBS has ~134
  teams and plays ~12 to 13 games, a bit over half of them against each other
  once bowls are counted).
- A game that already has counts is never requested again. A run narrowed to a
  week requests that week's games again so corrections flow through.
- At most `GAME_EFFICIENCY_MAX_CALLS_PER_RUN` calls per run (default 60), oldest
  games first. A season backfill is spread over several runs: about 12 runs of 60
  for one season.
- `GAME_EFFICIENCY_CONCURRENCY` (default 1, at most 4) fetches on that many
  threads. Call starts stay about a second apart across all of them, so a
  backfill is not faster than one call a second; the gain is that slow
  responses overlap instead of adding up. It changes speed only, never the
  calls per run or per month.
- **Per run:** up to 60 calls (the cap).
- **Per month:** in season, the weekly sync requests the week's new FBS games:
  about 45 to 65 a week, so roughly **200 to 260 a month** on top of the 260 to 350
  the rest of the app uses. That fits the 1,000-call free tier, but only just if a
  backfill runs in the same month. Backfill past seasons in off-season months
  (a season is ~700 calls, so one season a month at most on the free tier).
- Registered with `season_calls=0` and `week_calls=0`, because the cost depends on
  the switch and the cap; the first-sync estimate and the weekly projection do not
  count it. The manual sync and backfill wizards and `cfbd_backfill` price it with
  `estimate_calls` instead: eligible games, capped at the per-run limit (0 while
  the switch is off; the cap for a season with no games stored yet). The quota guard still pauses it with the other non-essential syncs.

Page requests never call CFBD.

## Loading it, and updating your snapshots

Seeding replays recorded responses through the same syncs, so the
`/game/box/advanced` responses must be **in the snapshot** and the switch must be
**on while seeding**. A seed reads those files without the one-second pause
between games that a live sync keeps for CFBD's rate limit (and ignores
`GAME_EFFICIENCY_CONCURRENCY`), so loading a season takes seconds, not minutes. To add them to snapshots you already built
(`docs/dev-seed.md`, sections 3 and 4):

1. **Pick the month.** One season is about 700 calls and the free tier is
   1,000 a month, so load **one season per month**, in a month with little
   other syncing. Check `/ops/` for the quota first.
2. **Turn it on, with a higher cap, where your CFBD key lives** (your own
   machine or first codespace, not a throwaway one):

   ```sh
   FEATURE_GAME_EFFICIENCY=true GAME_EFFICIENCY_MAX_CALLS_PER_RUN=800 ...
   ```

   Set both in `.env` (or the admin, *Core → Site settings*) and restart the
   `web` and `worker` roles. Leave the cap at 60 to spread a season over about
   a dozen runs instead.
3. **Load one season.** At `/ops/sync/`, open the backfill wizard, pick the
   season, tick **only** `game_advanced` and confirm (it estimates one call per
   game still without counts, up to the cap). The CLI `cfbd_backfill` cannot do this: it
   treats a loaded season as done. Run the wizard again until the run reports
   no rows written: games with counts are skipped, so a rerun costs nothing.
   Every response is archived as it arrives.
4. **Check it worked.** Build a ranking with PPA or success rate, turn on
   *Last N games* or *FBS only*, and preview: the stat is no longer listed as
   unavailable.
5. **Re-export that season** (no CFBD calls). Export keeps the newest archived
   response per request, so the new per-game requests are included:

   ```sh
   uv run python manage.py export_cfbd_snapshot --season 2025 --output snapshots/
   ```

   Only re-export seasons you changed; the other `cfbd-<year>.tar.gz` files
   stay as they are.
6. **Replace the asset in the private release:**

   ```sh
   unset GITHUB_TOKEN && gh auth login   # codespaces only
   gh release upload snapshot snapshots/cfbd-2025.tar.gz \
     --repo <you>/cfb-snapshots --clobber
   ```

7. **Seed with the switch on.** `seed_dev_data` runs `game_advanced` only while
   `FEATURE_GAME_EFFICIENCY` is true, so a snapshot with the data still loads
   without it when the switch is off:

   ```sh
   FEATURE_GAME_EFFICIENCY=true scripts/seed_private.sh --reset <you>/cfb-snapshots@snapshot
   ```

   A request the snapshot lacks is skipped and counted, so an older snapshot
   still seeds everything else. Seeding makes zero CFBD calls and the cap does
   not apply to a replay beyond its size: set it to at least the season's games
   (800) when seeding.

## Model integrity

Counts describe a game after it was played, like every box-score row. They are
read only for games that kicked off **before the cutoff**, through the same loader
as other box scores, so a model cannot see a later game
(`rankings/tests/test_game_efficiency_rankings.py::test_no_lookahead_later_games_do_not_change_the_rate`).
The sync only writes rows for completed games.

## Opponent-adjusted stats

Still unavailable with a game filter. They need every game of every opponent, and
the counts here do not change that.

## Known limits and unverified assumptions

- **Throttling.** CFBD answers a burst of calls with a 429 and a short `Retry-After`; the client records that as "quota exhausted until" that time. The sync starts calls at least a second apart (across all workers when `GAME_EFFICIENCY_CONCURRENCY` is above 1) and waits out a throttle of up to five minutes, then carries on; a throttle seen by one worker holds back them all. A longer one is the monthly quota: the run fails with `CfbdQuotaExhaustedError` and a later run resumes, skipping finished games. Hitting `GAME_EFFICIENCY_MAX_CALLS_PER_RUN` is not an error: the run ends normally, and you run it again for the rest.
- **The request takes the game as `id`** (`/game/box/advanced?id=<game id>`). The first version sent `gameId`, which CFBD refused with HTTP 400; fixed in the same PR (#578).
- **The response shape is checked against one real response** (a 2025 game, recorded 2026-12-15). The parser reads `teams.ppa[]` (`plays`, `overall.total`, which is PPA per play), `teams.successRates[]` and `teams.explosiveness[]` (`overall.total`) and `teams.havoc[]` (`total`, `frontSeven`, `db`), keyed by team name; the names match the stored school names. A team's `havoc` entry is the havoc its **defense** created: the rates only come out as whole event counts over the opponent's play count (0.309 x 55 = 17, but 0.309 x 41 is not whole). The real response has no `ppa[].cumulative`, so total PPA is PPA per play times plays (the separate `cumulativePpa` section is rounded to 0.1, so it is not used). The test fixture (`game_box_advanced_example.json`) is that response with team names replaced and the unused sections (players, passing, rushing) dropped. Every field is read defensively and a game whose response does not name both teams is skipped with a warning.
- **HTTP 204.** For some games CFBD answers 204 with an empty body: it has no advanced box score. The client raises `CfbdNoContentError` (logged as OK with status 204, shown in the API call inspector) and the sync skips the game without an error. The game is asked about again only after a wait read from the call log: 7 days for a game that started within 30 days (the data may still be coming), 60 days for an older one. Waiting games use no calls and none of the per-run cap, and the estimate leaves them out.
- Team names are matched to the stored school name.
