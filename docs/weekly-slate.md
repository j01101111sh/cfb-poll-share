# Weekly slate

`/predictions/week/<week>/` (`predictions:week`) lists every game of one week
with the picks that models have **locked**. `/predictions/week/` redirects to
the next week that still has a game to play (or the last week of the season).
It reads the warehouse only and never calls CFBD; there is no schema change.

- **Filters** (query string, so a view is a link): `season` (default: the
  current season, else the newest with games), `part` (`regular` or
  `postseason`) and `view` (`all` or `disagreements`).
- **Which picks:** locked `Pick` rows only. Provisional previews, voided picks
  and no-pick rows never appear. Models shown are the public ones
  (`instance_public`) plus the viewer's own, whatever their visibility.
  Staff see the same as any member.
- **Per game:** the Vegas favorite and home spread (the consensus line as it
  stood at the earlier of now and kickoff), the home/away vote count, the model
  consensus (strict majority, "tied" otherwise), and each model's pick with its
  home margin. Each game links to its game page.
- **Disagreement:** the minority side holds at least a third of two or more
  picks, or at least half of the picks go against the Vegas favorite
  (`MIN_SPLIT_SHARE`, `VEGAS_DISSENT_SHARE` in
  `predictions/services/weekly_slate.py`). "Biggest disagreements" lists only
  those games.
- **Recap:** final games mark each pick right or wrong (straight up, ties
  ungraded). Below the list, each model's record on the week's final games and
  the games that split the models into right and wrong, which are the results
  that moved the leaderboard. These always cover the whole week, even when the
  list is filtered.
