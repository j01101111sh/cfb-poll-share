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
   or pending in words, and the totals beside two baselines.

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

## Baselines

- **Committee seeds:** the better seed wins every game, picked up front and
  scored by the same rules.
- **Vegas favorites:** the consensus favorite at kickoff in each *real* game
  (only lines fetched before kickoff are read). It is picked game by game, so it
  sees real matchups that a bracket filled in up front cannot. Games with no
  line, a pick'em or no real matchup yet are no calls. Read it as a ceiling-style
  comparison, not a like-for-like one.

## What-if from a ranking

The field page can seed the top 12 of one of your rankings in order and set it
beside the real field. It only reads the ranking and stores nothing. The format's
own selection rules (such as automatic bids for conference champions) are not
applied, because the champions are not in the warehouse.

## Migration

`predictions/0011_playoff_brackets` adds `PlayoffField`, `PlayoffSeed`,
`Bracket` and `BracketPick`, plus the immutability triggers.
