# Head-to-head matchup (E11-04)

`/matchup/` (`stats:matchup`) puts two teams side by side, stat by stat. It is
public, reads only the warehouse and never calls CFBD.

| Query param | Meaning |
| --- | --- |
| `team` | Team A, a `Team` primary key (the team profile's compare link sets this) |
| `vs` | Team B, a `Team` primary key |
| `season` | Season year; the latest season both teams have by default |
| `site` | `neutral` (default), `a-home` or `b-home`; only the projection uses it |
| `model` | Slug of a predictive model, for the optional projection |

Unknown values are ignored, so an old shared link still opens. The form is a
plain GET form, so the address always holds both teams and every option.

## Bars

Each stat in `PERCENTILE_STAT_KEYS` (the same list as the team profile) shows
both teams' value and FBS percentile. The percentile is already adjusted for
polarity, so a longer bar is always better and the side with the higher
percentile is the stronger one. The stronger side gets an outline and a
"Stronger" label (not colour alone). A tie or a missing value highlights
neither. At 360 px each stat stacks into one column; from `sm` up the two
teams sit side by side.

## Projection

Pick one of your predictive models to see a forecast for this game, with a
neutral-site or home-field toggle. It is an **unlocked preview**: not a pick,
nothing is stored or graded, and the model is not locked
(`predictions.services.matchup_projection`). Teams are scored from games played
before now, as the real pick run does. A model that has not made its first pick
uses the documented default `k` and `sigma` (ADR 0006).

The picker lists the viewer's own live models. Any signed-in member can open a
model by its slug in the URL, as for the model page. Anonymous visitors see the
bars and a sign-in prompt instead of a projection. If a team cannot be scored
yet (for example before week 1), the page says which team and shows no
forecast.

Cost: 4 queries per bar per team, plus one as-of scoring run for a projection.
