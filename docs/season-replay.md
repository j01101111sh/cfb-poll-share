# Season replay harness

E9-07. Real games are months away, so the whole pipeline (lock, final, grade)
is tested on a season that has already been played.

```
uv run python manage.py replay_season          # the committed recording
uv run python manage.py replay_season 2024 --from /path/to/snapshot
```

It makes no CFBD calls and no network requests, and only runs under the dev
and test settings, because it rewrites game rows while it works.

## What it does

1. **Load.** If the database has no games, the season is loaded from recorded
   responses through the normal syncs (the same as `seed_dev_data`). The
   default is the recording in `core/tests/fixtures/cfbd/`. With games already
   loaded it uses them.
2. **Rewind.** Every finished game is turned back into a scheduled one: no
   score, not completed, and its box score set aside. Polls are dated to the
   first kickoff of their week and betting lines to a day before their game,
   because the seed stamped them with today. CFBD gives no fetch time for
   lines, so that day is an assumption of the harness.
3. **Model.** On a fake clock, a week before the first kickoff, it makes a
   throwaway account (`replay-harness`, no password) and a ranking of two
   box-score stats (total yards, turnovers lost), and makes that predictive.
4. **Walk.** The clock moves through the season in order:
   - when a game's lock window opens, the real lock sweep runs, exactly as the
     scheduler would run it;
   - four hours after kickoff the game's score and box score are put back and
     grading runs as a finished sync would trigger it.
5. **Audit.** It fails if any of these is false:
   - every pick was made before its game's deadline (kickoff), and no earlier
     than the data it used;
   - no pick, and none of the model's frozen fields, changed after locking;
   - no game was graded before it was final;
   - every final game was graded, and grading again changes nothing.
6. **Repeat.** It runs the season a second time and compares a digest of every
   pick, grade and missed lock. The fake clock makes the pick times part of the
   digest, so a difference in anything, including timing, fails the command.

Both runs are rolled back, so the database is left as loaded. `--keep` keeps the
last run so its grades can be looked at. A kept season cannot be replayed again
until it is reseeded (the grade ledger would hide the new picks). `--single`
runs once and skips the repeat.

## In tests

`predictions/services/replay.run_replay(season)` does steps 2 to 5 and returns
a `ReplayReport` (with `digest`). It is meant to run inside
`transaction.atomic()` and roll back. `predictions/tests/test_replay.py` builds
a four-team, three-week season with factories and replays it; one test runs the
command on the committed recording. The whole file takes a few seconds, far
inside the five-minute budget.

## Limits

- The committed recording is a trimmed, anonymised 2025 season (a handful of
  games, box scores for week 1 only), so it exercises the machinery but makes
  few or no picks. The 2026 season does not exist yet. Once it has been played,
  record it (see the dev seed guide) and pass it with `--from`, or load it
  first. The harness itself needs no change.
- The recipe is fixed. It tests the pipeline, not a particular model.
- Games the feed cancelled, and games with no kickoff, are left as they are.
