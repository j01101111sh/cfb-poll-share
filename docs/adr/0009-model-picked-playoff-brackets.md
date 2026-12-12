# 0009. Model-picked playoff brackets

- Status: Accepted (extended by [0016](0016-human-bracket-entries-and-pool.md))
- Date: 2026-12-09
- Issue: #465 (E13-21), for #438 (E14-20)
- Deciders: `j01101111sh`

## Context

E14-20 lets a user's predictive model pick the winner of every playoff game
before the first kickoff, then grades those picks as the games finish. The
design is described in [`docs/playoff-brackets.md`](../playoff-brackets.md).
PR 450 shipped it without an ADR, so the decisions below were only in that
document and in the code. This ADR records them so later work (the 24-team
format, grading changes) follows them.

Constraints:

- **Model integrity.** No information from after kickoff may reach a pick, and
  a locked pick is immutable. A bracket is picked up front, so a later-round
  pick must not see the playoff itself.
- **Quota.** Brackets add no CFBD calls. Page requests never call CFBD.
- **Formats change.** The 12-team format is used now and a 24-team format is
  expected next season, with rules that are not final.
- **Single-user instance, CFBD terms.** Private caching is fine and public
  republishing of bulk data is not. Josh confirmed brackets can be public
  because they hold picks and scores, not CFBD data in bulk.

## Options considered

### Option A: Derive the field from CFBD

Build the seeds from rankings and results pulled from the API.

- Pro: no manual step.
- Con: CFBD has no playoff seeds, and the committee's bids (conference
  champions, byes) are not in the warehouse. Guessing them would put wrong
  teams in a locked bracket.

### Option B: Staff hand-enter the field, with formats as data (chosen)

Staff enter the team for each seed and the first kickoff. The format (rounds,
points, slots) lives in a validated JSON file.

- Pro: always correct, no quota, a new format is a data change.
- Con: one manual step a season.

### Option C: Pick round by round as games finish

- Pro: simpler matchups.
- Con: not a bracket. The point is a whole-bracket call made before kickoff.

## Decision

Option B, with these rules.

1. **Field.** Staff hand-enter seeds and the first kickoff in UTC. The field
   cannot change once that kickoff has passed.
2. **Formats are data.** `predictions/data/bracket_formats.json`, validated on
   load. `cfp-12` ships now. The 24-team format is a new entry once its rules
   are final, not new code. A bracket stores a copy of its format
   (`format_snapshot`), so editing the file never changes an existing bracket.
3. **Whole bracket up front, locked before the first kickoff.** A model picks
   every game in one transaction. Every seeded team is scored once, with the
   model's frozen recipe, from games before the cutoff (the lock moment). Later
   rounds reuse those scores, so no pick sees the playoff. Margin and win
   probability follow ADR 0006. Only round one gets home-field advantage. A
   team the model cannot score stops the build; nothing is guessed.
4. **Immutability.** `Bracket` and `BracketPick` refuse changes in Python and
   through database triggers (migration `predictions/0011`). Only the name and
   visibility change. A rebuild before kickoff is a new version with `parent`
   set.
5. **Scoring is March Madness style.** Straight-up winner picks, with points
   doubling each round: 10, 20, 40 and 80 in the 12-team format. The points
   live in the format. A pick scores only if the picked team wins that game.
   There is no partial credit.
6. **No extra CFBD calls.** The real bracket is read from games already
   synced.
7. **Visibility.** Brackets can be public, with the same visibility choices as
   rankings and models. Only the owner changes a bracket's name or visibility.
   Only staff touch the field.
8. **Baselines.** The committee-seed baseline stays. The Vegas-favorite
   baseline is removed from brackets, because it is picked game by game with
   real matchups and is not comparable to a bracket picked up front. Another
   thread is making that change; `docs/playoff-brackets.md` is updated there.

## Consequences

- A season needs a staff step to enter the field before brackets can be made.
- The 24-team format needs a JSON entry and tests, and no schema change unless
  its rules need a new kind of slot.
- Grading changes need a new ADR, because locked brackets are graded by the
  stored points.
- Later work must not derive seeds from CFBD or score a pick with anything
  known after the cutoff.

## Validation

`test_bracket_build.py` covers the no-lookahead rule, `test_bracket_formats.py`
checks the schema (including a 24-team, five-round format built as plain data),
`test_bracket_grading.py` covers scoring, and `test_bracket_views.py` covers
permissions and the lock.
