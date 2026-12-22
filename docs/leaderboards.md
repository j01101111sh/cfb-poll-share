# Leaderboards

`stats/services/leaderboard.py` answers every leaderboard request (E6-01).
Build a `LeaderboardQuery` and call `run_leaderboard`; it returns a
`LeaderboardPage` of `LeaderboardRow` dataclasses.

- **Inputs:** entity (`team` or `player`), season year, sort stat, columns
  (`stat_keys`), filters (conference, division, and position for players), an
  optional qualifier, direction, page and page size (at most 500).
- **Ranks:** SQL window functions over the whole filtered cohort, with standard
  competition ties (1, 2, 2, 4). Rank 1 is always the best value as
  `StatDefinition.higher_is_better` defines it. `direction` defaults to best
  first and only changes the listing order, never the ranks.
- **Team search:** `LeaderboardFilters.team_query` only hides rows. It is
  applied after ranking, so a team keeps the rank and percentile it has without
  the search; `total` counts the matching rows. Conference, division and
  position filters do narrow the ranked cohort.
- **Percentile:** 0 (worst) to 100 (best) in the cohort.
- **Cost:** three queries per page (definitions, ranked rows, column values),
  however large the page.
- **Qualifier:** `QualifierFilter(stat_key, minimum)` drops entities below the
  minimum of a sample stat. With `include_unqualified=True` they are listed
  after the ranked rows instead, with `rank=None`, `percentile=None` and
  `qualified=False`; ranks and percentiles cover qualified rows only, and
  `total` counts every listed row. `player.games_played` is a valid qualifier
  stat on player boards (distinct games with box-score rows).
- **Derived stats:** derived team stats rank like stored ones. Each is defined
  once, as an expression in `derived_team_stats.EXPRESSIONS`; Python evaluates
  it for shown columns and `derived_sql.py` turns the same expression into SQL
  for ranking. A test checks the two agree for every expression. A team season
  with a missing input or a zero divisor has no value and is not ranked.
- **Game results:** points per game, points allowed per game and scoring margin
  rank too. Their inputs are totalled from counted `Game` rows (see
  `docs/team-season-stats.md`), which costs one extra query for the shown
  teams' totals (four queries a page instead of three).
- **Net efficiency stats:** `team.net_*` (24 of them) are derived stats equal to
  what a team does minus what it allows, such as net success rate = success rate
  minus success rate allowed. Havoc and stuff rate are defence minus offence
  (created minus allowed). Net stats are always higher-is-better, are null when
  either side is null, and sit in the Efficiency tab. Total PPA (a volume) and
  stats with no allowed counterpart (third-down rate) have no net version.
- **Record tab:** win percentage, wins, losses and strength of schedule, from
  the same game rows. Strength of record (`team.strength_of_record`) ranks
  low-first and is available as a column and ranking component, not in a tab.
  See `docs/team-season-stats.md` and ADR 0008.
- **Limits:** `player.games_played` is counted from the games a player has box-score rows for, so it can be used as a qualifier. Other derived player stats show as `None`.

## Team leaderboard page (E6-03)

<img src="images/leaderboards-desktop.png" alt="Team leaderboard, desktop" width="640"> <img src="images/leaderboards-mobile.png" alt="Team leaderboard, 360 px phone" width="180">

`/leaderboards/` (`stats:leaderboards`, the name the primary nav looks for)
shows ranked team stats. `stats/services/team_leaderboard_page.py` turns the
query string into the page; the view is thin.

- **Tabs:** offense, defense, special teams and efficiency, defined in
  `stats/services/leaderboard_tabs.py`. Each lists stat keys; the first four
  are headline stats. Rank, team and the sort stat plus two headline stats are
  columns of every row; the rest, conference and percentile are in the row
  drawer. Every tab stat can be chosen with "Rank by".
- **URL state:** `category`, `stat`, `dir` (`asc` or `desc`), `season`,
  `conference`, `division` (`fbs`, `fcs`, `all`; default `fbs`), `q` (team
  search; ranks do not change) and `page`.
  Bad values fall back to defaults instead of erroring, and a page past the end
  shows the last page. Switching tabs keeps season, conference and division.
- **Partial updates:** `#leaderboard` is the swapped region (ADR 0004). Sort
  links, tabs, pagination and the GET filter form are plain HTML, so they work
  without JavaScript; htmx boosts them and pushes the URL.
- **Minimum sample:** for a stat with a sample basis the filter bar shows
  "Minimum <basis>" (`minimum`, placeholder is the scaled default, 0 turns it
  off) and "Show teams below the minimum" (`show_all`). Teams below it are left
  out, or listed last with a dash for rank and percentile.
- **Not offered:** stats that are not rankable. The Scoring tab lists scoring
  margin, points per game and points allowed per game.

## Player leaderboard page (E6-04)

<img src="images/player-leaderboards-desktop.png" alt="Player leaderboard, desktop" width="640"> <img src="images/player-leaderboards-mobile.png" alt="Player leaderboard, 360 px phone" width="180">

`/leaderboards/players/` (`stats:player-leaderboards`) ranks players. It reuses
the team page's template, htmx region, URL rules and minimum-sample controls;
`stats/services/player_leaderboard_page.py` builds it. A Teams / Players switch
sits above the category tabs on both pages.

- **Tabs:** passing, rushing, receiving, defense, kicking, punting and returns
  (`PLAYER_TABS` in `leaderboard_tabs.py`).
- **Position filter:** `position` is a CFBD position code; the choices are the
  positions with stats in the season. An unknown code shows everyone.
- **Default columns by position:** with no `category` in the URL the position
  picks the starting tab (`POSITION_TABS`: QB passing, RB rushing, WR and TE
  receiving, defenders defense, K kicking, P punting). A named `category` wins.
  The filter bar leaves `category` empty unless the URL named one, so changing
  the position again re-picks the tab.
- **Minimum sample:** same as the team page (`minimum`, `show_all`); counting
  stats such as yards have no minimum.
- **Profile links:** player and team names link to `stats:player-profile` and
  `stats:team-profile` (each taking `pk`). The team board links the team name too.
  Each board adds one query per page to map row ids to profile ids; if a route is
  not registered the name stays plain text and that query is skipped.

## Caching and indexes (E6-07)

`stats/services/leaderboard_cache.py` wraps `run_leaderboard` as
`cached_leaderboard`; the team and player pages call it for every query.

- **Key:** the whole query (season, sort stat, columns, filters, qualifier,
  direction, page) hashed, plus the season's data version.
- **Invalidation:** `stats/receivers.py` listens for `sync_completed` and
  replaces that season's version with a new random token, so all its pages
  rebuild on the next request. Other seasons keep their entries. Game status
  runs (`Kind.STATUS`) are ignored: they never change leaderboard stats. The
  version is a token rather than a counter, so a version lost from the cache
  can never make an old page match again. Pages also expire after six hours,
  which covers changes the version cannot see, such as a stat definition
  edited by a deploy.
- **Cost:** no CFBD calls. A hit runs no leaderboard SQL; the page still reads
  the season list, conferences and stat definitions.
- **Seasons list:** `Exists` per season instead of a distinct join over the
  stat table, which grew with every synced season (38 ms with 16 seasons of
  data, now about 1 ms).
- **Indexes:** the fact tables have no season column, so a `(season, stat,
  value)` index is not possible without copying the season onto about 40,000
  team and 100,000 player rows a season (ADR 0005 does not). Instead the
  planner starts at `TeamSeason.season_id` and probes the unique
  `(team_season, stat_definition)` index. `EXPLAIN` on 16 seasons of team
  data (about 1 million rows) and one season of 96,000 player stats shows
  that plan, at 0.5 ms and 7 ms. A `(season, position)` index on
  `PlayerSeason` was tried and the planner ignored it, so none was added.
- **Budget:** a test builds a full FBS season (134 teams, 110 stats each) and
  asserts an uncached `/leaderboards/` request takes under 1 s.

## Column picker (E6-06)

Both boards have a "Columns" panel (`stats/services/column_picker.py`).

- **URL state:** `cols` is a comma list of stat keys in display order. The panel's
  checkboxes send `cols` once per box; `stats/views/query_params.py` joins them.
  Nothing is stored per user, so a view is shared by sharing its URL.
- **What it picks:** the stats shown in each row (at most 6). The sorted stat is
  always first. The category's other stats stay in the row's drawer.
- **Defaults:** with no valid `cols`, each category shows its sort stat and the
  next two stats of its list (its headline stats), so passing shows passing
  yards, touchdowns and completion percentage.
- **Links:** sort links, pagination and the filter bar keep `cols`. Changing
  category drops it, because the stats differ. "Default columns" clears it.
- **Bad values:** unknown keys are ignored, and a list with no valid key is the
  default.
- **Order (E14-04):** `cols` order is the display order. Under the checkboxes the
  panel lists the columns after the sort stat, each with "Move left" and "Move
  right" links (plain links to the same board with `cols` swapped, 44 px
  targets, so they work with touch, mouse, keyboard and no JavaScript). The sort
  stat always leads and has no controls; sorting and ranks do not change. Once
  customised, the checkboxes list the shown stats first in order, so "Apply
  columns" keeps the order. A saved default stores the same ordered list; an
  older default simply keeps the order it was saved in. There is no drag handle.

## Saved default columns (E6-09)

A signed-in member can keep their own column choice.

- **Model:** `LeaderboardColumnPreference`, one row per user, board (`team` or
  `player`) and category, holding the ordered stat keys. Deleting the user
  deletes their rows.
- **Order of precedence:** `cols` in the URL, then the member's saved default
  for that board and category, then the category default. The filter bar only
  copies a URL choice into its hidden `cols`, so a saved default stays saved.
- **Saving:** the Columns panel has "Save as my default", which saves the
  columns on screen now, and "Clear my default". Both POST to
  `stats:save-columns` (`/leaderboards/columns/`), which needs a login, acts on
  the signed-in member only and redirects back to the board. The address is
  rebuilt from the board name and the checked filter settings (`return_query`),
  never copied from the request.
- **Rules:** `stats/services/column_preferences.py` checks the board, category
  and keys (unknown keys are dropped, at most 6 are kept, none valid is refused).
  Anonymous visitors see no save controls and keep the URL-only behaviour.

## Minimum samples (E6-02)

`stats/services/qualifiers.py` turns a stat's `sample_basis` and
`default_qualifier_minimum` into a `QualifierFilter`:

- `resolve_qualifier(definition, season, minimum=None)` returns a
  `ResolvedQualifier` (the filter plus basis, effective minimum, full-season and
  scaled defaults, and whether the user changed it) or None when there is no
  minimum.
- **Sample stat by basis.** Teams: games `team.games`, plays `team.off_plays`
  (`team.def_plays` for `team.def_*` and `yards_per_play_allowed`). Players:
  pass attempts `player.passing_attempts`, rush attempts `player.rushing_carries`,
  receptions `player.receiving_receptions` (CFBD has no targets), field goal
  attempts, punts, returns (`kick_returns`, or `punt_returns` for punt return
  average), games `player.games_played`.
- **Scaling.** The default is a full-season sample. It is multiplied by
  `season_progress`: the most `team.games` any team has stored, over
  `FULL_SEASON_GAMES` (12), capped at 1, and rounded up. Six of twelve games
  halves a 100-attempt minimum to 50.
- **User minimum.** The filter bar's value is used as given (not scaled); 0 turns
  the minimum off. The bar should start from `scaled_default`.
- Defaults live in `stats/data/stat_definitions.json`: team rates 300 plays or 6
  games, player rates as before. Edit the file to tune them.
