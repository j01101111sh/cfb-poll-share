# Model-picked playoff brackets

E14-20 (#438). A user's predictive model picks the winner of every playoff game
up front, before the first kickoff. The bracket is locked, then graded against
what really happens as games finish. Pages live under `/brackets/`.

## Flow

1. **Staff enter the field** at `/brackets/field/edit/?season=2026&format=cfp-12`
   (a link on `/brackets/`): the team for every seed and the first kickoff in
   UTC. The field is hand-entered, never derived from CFBD. It cannot change
   once that kickoff has passed.
2. **An owner previews a bracket.** On the field page
   (`/brackets/field/<season>/<format>/`) they choose one of their models and
   see every pick, round by round. Nothing is stored and the model is not locked.
3. **They lock it.** One POST writes the bracket and all its picks in a
   single transaction. From that moment the picks never change.
4. **It is graded as games finish.** The bracket page (`/brackets/<slug>/`)
   shows the picked bracket and the real one, each pick marked correct, wrong
   or pending in words, and the totals beside the committee-seed baseline.

Brackets are public to every signed-in member when their visibility is "Everyone
on this instance", as with rankings and models. A link-only bracket opens by
its link and is listed only for its owner. Only the owner renames a bracket or
changes its visibility. Only staff touch the field.

## Formats are data

`predictions/data/bracket_formats.json` holds the formats and is validated on
load (`services/bracket_formats.py`). A format is the team count, the rounds
(name, points, neutral site or not) and a list of slots. Each slot has two
sides, and a side is a seed or the winner of an earlier slot. Seeds that first
appear in a later round are the byes. The shipped `cfp-12` has 5 v 12, 6 v 11,
7 v 10 and 8 v 9 in round one, with the 1 to 4 seeds meeting those winners.

The 24-team format next season is a new entry in that file, not new code. Its
rules are not final, so it is not shipped yet; `test_bracket_formats.py` builds
a 24-team, five-round format as plain data to show the same schema and checks
accept it. A bracket keeps a copy of its format (`format_snapshot`), so editing
the file never changes a bracket that exists.

## How picks are made (no lookahead)

- Every seeded team is scored once, with the model's frozen recipe, from games
  that kicked off before the **cutoff** (the moment the bracket locks).
  `Bracket.cutoff` records it. Every later round uses the same scores, so a
  round-three pick cannot see anything from the playoff itself.
- The matchup of a later slot is made from the earlier picks. Each pick stores
  the two teams, their seeds and `home_from` / `away_from`, the earlier slots
  that fed it (blank for a seed).
- "Home" is the better seed. Only round one gets the model's home-field
  advantage; later rounds are neutral (`neutral_site` per round in the format).
- Margin and win probability are the ADR 0006 numbers (`k`, `sigma`, HFA).
  Creating a bracket stores the model's `k` and `sigma` if they are not stored
  yet and locks the model, as the first pick does.
- A team the model cannot score stops the whole bracket with a message. A guess
  is never made.
- Brackets close at the field's first kickoff. They also close if a real playoff
  game between two field teams has already kicked off, in case the kickoff was
  entered late. The clock is read again inside the transaction.
- Locked rows are immutable: `Bracket` and `BracketPick` refuse changes in
  Python, and database triggers (migration `0011`) refuse them in raw SQL.
  Only the name and visibility change. A rebuild before the kickoff is the next
  version (`parent` is set); the first stays on record.

## Scoring

March Madness style (Josh, 2026-12-08). A correct pick earns its round's points,
which double each round: 10, 20, 40 and 80 for the 12-team format. The values
live in the format. A pick scores only if the picked team really wins *that
game*, so a team picked to go deep that loses early earns nothing in later
rounds. There is no partial credit. A pick whose team has already lost counts as
wrong at once, and "best case" is the points earned plus every pick still alive.

The real bracket is read from games already synced, so nothing here calls CFBD
(not `quota-impact`). A slot's real matchup is built from the seeds and the real
winners of its feeders, and its game is the postseason game between those teams.

## Baseline

- **Committee seeds:** the better seed wins every game, picked up front and
  scored by the same rules.

## What-if from a ranking

The field page can seed the top 12 of one of your rankings in order and set it
beside the real field. It only reads the ranking and stores nothing. The format's
own selection rules (such as automatic bids for conference champions) are not
applied, because the champions are not in the warehouse.

## Your own bracket and the pool (#503, ADR 0015)

Members can fill in a bracket by hand and compete against the models.

- **Enter** at `/brackets/field/<season>/<format>/enter/`. Pick the winner of
  each game. A game opens once the games that feed it have a pick, so pick a
  round, save, and the next round opens. A member has one entry per field.
- **Changing picks.** Until the first kickoff (the same moment model brackets
  lock) the picks can change. Changing an early pick clears later picks that
  depended on it. After the lock the picks are never written again. Name and
  sharing can change at any time. Only the owner edits an entry, staff included.
- **Hidden until the lock.** Other members cannot see your picks before the first
  kickoff. Your entry is on the pool table only if you share it with everyone on
  this instance (the default is link-only).
- **Not a model.** A hand-made bracket has no model behind it and never appears on
  the predictive leaderboard (`/predictions/`).
- **Grading** is the model bracket's: a pick scores only if that team wins that
  game, 10, 20, 40 and 80 points. A game you did not pick earns nothing.
- **The pool** (`/brackets/field/<season>/<format>/pool/`) ranks members and models
  together by points, then best case. Equal points share a rank. The committee-seed
  baseline sits beside them, unranked.
- **Paths to win.** Once the semifinals are set, the pool lists every way the rest
  of the playoff can end (up to 8 outcomes) and says, for each entry, whether it has
  clinched first place (a tie for first counts), is eliminated, or is alive and in
  which outcomes. It makes no claim about how likely an outcome is, and it reflects
  the entries the viewer can see.

Pages: `/brackets/entries/<slug>/` (an entry) and its `settings/`. No CFBD calls.

## Migration

`predictions/0011_playoff_brackets` adds `PlayoffField`, `PlayoffSeed`,
`Bracket` and `BracketPick`, plus the immutability triggers.

`predictions/0014_human_brackets` adds `HumanBracket` and `HumanBracketPick`.
