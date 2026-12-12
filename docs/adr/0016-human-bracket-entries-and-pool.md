# 0016. Human bracket entries and a bracket pool

- Status: Proposed
- Date: 2026-12-12
- Issue: #503
- Deciders: `j01101111sh`

## Context

[ADR 0009](0009-model-picked-playoff-brackets.md) lets a user's predictive model
pick a whole playoff bracket before the first kickoff. #503 lets members fill in a
bracket by hand and compete against the models. The issue asks to amend ADR 0009;
because accepted ADRs are not edited (`docs/adr/README.md`), this ADR extends it
and ADR 0009 points here from its status line.

Constraints:

- **Model integrity.** A hand-made bracket is not a model. It must never reach the
  predictive leaderboard or be classified as predictive.
- **Same lock.** Entries lock when model brackets do: the field's first kickoff.
- **Quota.** No CFBD calls. The real bracket is read from games already synced.
- **Fairness.** A member must not copy another member's picks before the lock.

## Options considered

### Option A: Reuse `Bracket` with an optional model

- Pro: one table, one page.
- Con: `Bracket` is immutable by design (Python and database triggers) and carries
  the model's margin numbers. Making `model` optional weakens both guarantees and
  puts human rows one filter away from the predictive leaderboard.

### Option B: A separate `HumanBracket` type (chosen)

- Pro: no path to the leaderboard, which only reads predictive models. Picks can
  change until the lock without loosening `Bracket`'s triggers.
- Con: a second model, and a small amount of duplicated page code.

## Decision

Option B, with these rules.

1. **Separate type.** `HumanBracket` (owner, field, name, visibility) and
   `HumanBracketPick` (slot, picked team). It has no model, no score snapshots and
   no probabilities. It is never part of the predictive leaderboard.
2. **One entry per member and field.** Saving again replaces the picks.
3. **Editable until the lock.** Picks change only before the field's first kickoff
   (or an already-played playoff game, as in ADR 0009). After that the service
   refuses to write picks. Name and visibility stay editable. Only the owner edits
   an entry, staff included.
4. **Matchups are derived, not stored.** A game's two teams are rebuilt from the
   field's seeds and the earlier picks. A pick that is not one of its game's two
   teams is dropped with every pick that depended on it.
5. **Hidden until the lock.** Other members' picks are not shown before the first
   kickoff. The owner always sees their own.
6. **Same grading.** Entries are graded by `bracket_grading.grade_picks`, the
   rules of ADR 0009: a pick scores only if that team wins that game. A game with
   no pick earns nothing.
7. **Pool.** One table per field ranks every entry the viewer may see (public
   ones plus their own), members and models together, by points and then best case.
   Equal points share a rank. The committee-seed baseline is shown, unranked.
8. **Paths to win.** Once every game before the last two rounds has a winner,
   every outcome of the open games is enumerated (at most 8 in the 12-team format).
   An entry is clinched if it finishes first (ties count) in all of them, eliminated
   if in none, otherwise alive with the outcomes listed. No probabilities are given.

## Consequences

- A season needs no extra staff step beyond the field of ADR 0009.
- The 24-team format enumerates at most the same last-two-rounds games, so the
  scenario code needs no change.
- Pool tables differ per viewer because visibility is per entry.
- Changing how brackets are graded needs a new ADR, as in ADR 0009.

## Validation

`test_human_bracket.py` (rules, lock, ownership, hidden picks),
`test_bracket_pool.py` (ranking, scenarios) and `test_human_bracket_views.py`
(permissions for member, staff and anonymous, round-by-round entry).
