# Runtime settings

Most settings are read once at startup. A few can change while the app runs,
so the host can adjust them in the admin without a restart. Each one resolves
in this order:

1. **Environment variable.** If it is set (and not empty), it wins. The admin
   shows the value as read-only, with the source "environment".
2. **Database.** The value saved under *Core → Site settings* in the admin.
3. **Default.** The setting's default for the instance profile, else its plain
   default.

Every setting is listed, with its type and default, in the generated
[configuration reference](configuration.md).

An empty variable counts as unset, so the blank lines in `.env.example` leave
every setting to the admin.

| Key                                 | Type   | Default                      | Purpose                                                              |
| ----------------------------------- | ------ | ---------------------------- | -------------------------------------------------------------------- |
| `INSTANCE_PROFILE`                  | choice | `friends`                    | `friends` or `public`. Changes the defaults of other keys.           |
| `SITE_TIME_ZONE` | timezone | `America/New_York` | Zone for visitors and members without their own; log timestamps use the environment value. See docs/logging.md. |
| `REGISTRATION_MODE`                 | choice | `invite_only`                | `invite_only`, `open` or `disabled`. See docs/accounts.md.              |
| `SIGNUP_MAX_PER_IP`                 | int    | `5`                          | Accounts one client IP may create through open signup per window. See docs/accounts.md. |
| `SIGNUP_WINDOW_MINUTES`             | int    | `60`                         | Minutes in the open-signup counting window.                          |
| `FORUM_MIN_ACCOUNT_AGE_MINUTES`     | int    | `10` public, `0` friends     | Minutes an account must exist before it can post in the forum. See docs/forum.md. |
| `FORUM_MAX_POSTS_PER_HOUR`          | int    | `10`                         | Forum threads and replies one member may post per hour. See docs/forum.md. |
| `FORUM_EDIT_WINDOW_MINUTES`         | int    | `30`                         | Minutes after posting that an author may edit their post; `0` is no limit. See docs/forum.md. |
| `NOTIFICATION_RETENTION_DAYS`       | int    | `90`                         | Days to keep a read notification; unread ones are kept. See docs/notifications.md. |
| `NOTIFY_SYNC_SCHEDULED_COMPLETIONS` | bool | `false` | Tell staff when a scheduled weekly or game status sync finishes. Manual runs always notify. See docs/notifications.md. |
| `EXPORT_MAX_PER_USER`               | int    | `20`                         | Exports one member may start per window. See docs/exports.md.        |
| `EXPORT_WINDOW_MINUTES`             | int    | `10`                         | Minutes in the export counting window.                               |
| `FEATURE_FORUM`                     | bool   | `true`                       | Turns the forum on or off. See [Feature toggles](#feature-toggles). |
| `FEATURE_MODEL_COMMENTS`            | bool   | `true`                       | Turns comments on predictive models on or off. |
| `FEATURE_WEBHOOKS`                  | bool   | `true` friends, `false` public | Turns outbound webhooks on or off. |
| `FEATURE_SHARE_IMAGES`              | bool   | `true`                       | Turns share image cards on or off. |
| `FEATURE_NOTIFICATIONS`             | bool   | `true`                       | Turns in-app notifications on or off. |
| `FEATURE_EXPORTS`                   | bool   | `true`                       | Turns CSV, JSON, Excel and Reddit exports on or off. |
| `FEATURE_BACKTEST` | bool | `true friends, `false` public` | Turns web backtests on or off. |
| `FEATURE_SIMULATION` | bool | `true friends, `false` public` | Turns as-of-week simulation on or off. |
| `FEATURE_GROUP_POLL` | bool | true | Turns the Group Poll on or off. |
| `FEATURE_BRACKETS` | bool | true | Turns playoff brackets and the pool on or off. |
| `FEATURE_RANKING_MANUAL` | bool | true | Allows new hand-ordered rankings. |
| `FEATURE_RANKING_POINTS` | bool | true | Allows new game-points rankings. |
| `FEATURE_RANKING_FORMULA` | bool | true | Allows new formula rankings. |
| `FEATURE_RANKING_STAGES` | bool | true | Allows new multi-step rankings. |
| `FEATURE_RANKING_CONSENSUS` | bool | true | Allows new consensus rankings. |
| `FEATURE_RANKING_ADJUSTED` | bool | true | Allows starting a hand adjustment of a ranking. |
| `FEATURE_PLAYER_STATS` | bool | `false` | Loads and shows player stats: rosters, player season and game stats, the player leaderboard, profiles, search results and roster links. See docs/player-sync.md. |
| `FEATURE_GAME_EFFICIENCY` | bool | `false` | Loads per-game efficiency stats (PPA, success rate, havoc) from CFBD, one call per FBS game. See docs/game-efficiency.md. |
| `GAME_EFFICIENCY_MAX_CALLS_PER_RUN` | int | `60` | Most CFBD calls one sync run spends on them. |
| `GAME_EFFICIENCY_CONCURRENCY` | int | `1` | Fetch threads for that sync (1 to 4); same calls, faster backfill. |
| `CFBD_API_KEY`                      | secret | empty                        | CollegeFootballData key used by background syncs.                    |
| `PREDICTIVE_LEADERBOARD_MIN_GRADED` | int    | `10` friends, `25` public    | Graded games a model needs to rank rather than be listed provisional. |
| `LOCK_LEAD_MINUTES`                 | int    | `60`                         | Minutes before kickoff that picks are made and locked. See docs/lock-sweep.md. |
| `POSTPONEMENT_HOURS`                | int    | `24`                         | Hours a kickoff must move later after locking to void the pick. See docs/schedule-changes.md. |
| `SYNC_ENABLED`                      | bool   | `true`                       | Turns scheduled CFBD syncs on or off.                                |
| `SYNC_STATUS_INTERVAL_MINUTES`      | int    | `30`                         | Minutes between game-day status syncs.                               |
| `SYNC_WEEKLY_WEEKDAY`               | int    | `2`                          | Weekday (0 Monday to 6 Sunday) of the weekly in-season sync. See docs/weekly-sync.md. |
| `SYNC_WEEKLY_HOUR_UTC`              | int    | `9`                          | Hour (UTC) the weekly in-season sync starts.                         |
| `SYNC_WEEKLY_WEEKDAY`               | int    | `2`                          | Weekday (0 Monday to 6 Sunday) of the weekly in-season sync. See docs/weekly-sync.md. |
| `SYNC_WEEKLY_HOUR_UTC`              | int    | `9`                          | Hour (UTC) the weekly in-season sync starts.                         |
| `CFBD_BACKFILL_SEASONS`             | int    | `1`                          | Seasons the first sync loads, current included. See docs/first-sync.md. |
| `CFBD_MONTHLY_LIMIT`                | int    | `1000`                       | Monthly call allowance until a snapshot reports the real limit.      |
| `QUOTA_WARN_PERCENT`                | int    | `80`                         | Percent of the quota used at which the guard warns.                  |
| `QUOTA_PAUSE_PERCENT`               | int    | `95`                         | Percent used at which non-essential syncs pause; the rest is the reserve. |
| `QUOTA_SNAPSHOT_MIN_INTERVAL_MINUTES` | int  | `360`                        | Fewest minutes between post-sync `/info` snapshots.                  |
| `QUOTA_REFRESH_INTERVAL_DAYS`       | int    | `7`                          | Days between scheduled quota refreshes (needs `SYNC_ENABLED`).       |
| `QUOTA_CHECK_ON_CREATE`             | bool   | `false`                      | Check the quota once when a key is first set, even with syncs off.   |
| `RAW_ERROR_RETENTION_DAYS`          | int    | `30`                         | Days to keep archived bodies of failed CFBD calls. See docs/cfbd-client.md. |
| `RAW_ERROR_ARCHIVE_MAX_MB`          | int    | `25`                         | Most MB of failed-call bodies kept; the oldest go first.             |

An invalid environment value stops startup and names the variable. An invalid
saved value cannot be saved through the admin; if one gets into the database
some other way, it is ignored with a warning and the default applies.

## Reading a setting in code

```python
from core.services import runtime_settings

if runtime_settings.get_str("REGISTRATION_MODE") == "open":
    ...
threshold = runtime_settings.get_int("PREDICTIVE_LEADERBOARD_MIN_GRADED")
```

`get_str`, `get_int` and `get_bool` return the effective value and raise
`TypeError` for a key of another type. `resolve(key)` also says where the value
came from. Read the setting on each use instead of storing it in a module
constant, or a change in the admin will not take effect.

## Caching

Saved rows are cached in Redis as one entry. Saving or deleting a
`SiteSetting` drops it once the transaction commits, so every process sees a
change on its next read. Bulk writes such as `QuerySet.update()` skip the
signals; call `runtime_settings.invalidate_cache()` after one. The entry also
expires after an hour. If Redis is unreachable, settings resolve straight from
the database and a warning is logged.

## Secrets

`CFBD_API_KEY` is a secret. Staff manage it on *Core → Site settings → Manage
the CFBD API key* (`/admin/core/sitesetting/cfbd-key/`):

- **Set or rotate.** The value is encrypted with `FIELD_ENCRYPTION_KEY` (a Fernet
  key, see `config/secret_keys.py`) before it is saved, by
  `core.services.secret_settings.set_secret`. The page only ever shows a mask
  (the last four characters of long keys), and the change list hides secret rows.
- **Environment wins.** A key from the environment shows its source and is
  read-only; remove the variable to manage it in the admin.
- **Test key.** Calls CFBD `/info` once (one call of the monthly quota, no
  retries) and reports the tier and remaining calls.
- **Lost encryption key.** If `FIELD_ENCRYPTION_KEY` changes, saved secrets cannot
  be decrypted. They resolve as unset, a warning is logged and the page asks for
  the key again.

A secret row written by hand must hold a Fernet token; `SiteSetting.clean`
rejects plaintext.

## Feature toggles

Optional features have a `FEATURE_*` switch. An admin turns one off in the
admin (*Core → Site settings*) or with the environment variable. Off means:

- **Pages return 404**, through `core.middleware.feature_gate.FeatureGateMiddleware`,
  as if the feature did not exist. The URLs each feature owns are listed in
  `core/services/features.py`.
- **Links and panels are hidden.** Templates ask with `{% load features %}` and
  `{% feature "forum" as forum_on %}`.
- **Writes and outbound work stop.** Webhooks send nothing (queued deliveries
  wait and go out if the feature is switched back on) and no new notifications
  are stored. Staff webhooks do not depend on in-app notifications.
- **Saved data is kept.** Posts, comments, endpoints and notifications stay, so
  switching the feature back on restores everything.

**Ranking types.** The `FEATURE_RANKING_*` switches stop new rankings of a type
(hand-ordered, game-points, formula, multi-step, consensus) and hand adjustments.
Their create and preview pages return 404 and their buttons are hidden. Existing
rankings of the type stay viewable and editable, and forking one still works. The
default weighted ranking builder is always on.

**Game efficiency** (`FEATURE_GAME_EFFICIENCY`) is the one toggle that is off by
default, because it spends CFBD quota. It owns no pages: off means the sync makes
no calls. Stored counts are kept and keep working, so turning it off never
changes a ranking or a locked model (docs/game-efficiency.md).

**Player stats** (`FEATURE_PLAYER_STATS`) is the other toggle that is off by
default, because it also stops ingestion. Off means:

- The sync skips `players` and `player_season_stats`, and `game_stats` fetches only
  `/games/teams`. That is 18 fewer CFBD calls a season (roster 1, player season stats
  1, player box scores 16), and the first-sync, weekly and quota estimates leave
  them out.
- The player leaderboard, its export and player profiles return 404. The team
  page has no roster, the leaderboards have no Players tab, search finds only
  teams, and saved player views are hidden.
- **Player data already stored is kept**, nothing is purged, and switching it on
  again shows it and resumes syncing (docs/game-stats.md says how to fill weeks
  synced meanwhile). An install that already holds player data therefore sees it
  hidden after upgrading until the host turns the toggle on.

Rankings and models use team stats only, so they are the same either way.

Predictive models, picks, locking and grading are never switchable.

To add a toggle, add a `FEATURE_*` setting, a `Feature` entry listing its URL
names, and `{% feature %}` checks where templates link to it.

## Adding a setting

Add a `RuntimeSetting` to `RUNTIME_SETTINGS` in `config/runtime_settings.py`
and a blank line for it in `.env.example`. No migration is needed.
