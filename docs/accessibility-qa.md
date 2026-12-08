# Accessibility and mobile QA pass (E13-05)

What was checked, what was found and fixed, and what still needs a person with
a real phone or a screen reader. Re-run the automated part before each release.

## Automated pass (done 2026-12-08)

Method: Chromium (Playwright) against the dev server with the sample seed plus
demo rankings and a locked model with graded weeks, signed in as a superuser.
Pages: home, team and player leaderboards, rankings gallery, builder, ranking
results, predictions leaderboard, model page (scorecard and weekly accuracy
chart), game log, upcoming picks, team profile, matchup, search, profile,
invites, password change, `/ops/`, `/ops/sync/` and `/ui-kit/`.
Widths 360, 768 and 1280 px in light mode, plus 360 and 1280 px in dark mode.
Each page was checked for sideways overflow, interactive elements under
44 px, and axe-core 4.14 rules for WCAG 2.0 to 2.2 AA and best practice.

Result before the fixes: no horizontal overflow on any page at any width
(the 360 px chart on the model page included), and the findings below.
After: axe reports nothing on the checked pages.

| Finding | Fix |
| --- | --- |
| Drawer toggle `aria-label` contained the raw `<a>` markup of a linked team name, so the attribute broke and screen readers read HTML. | `Cell.plain_text` strips markup; the label reads "Show details for Ashford". |
| Warning text (`text-warning`) was 4.0:1 on white in light mode. | Darker light-theme `--color-warning` (now above 4.5:1). Dark theme unchanged. |
| Two `role="search"` landmarks on `/search/` had no distinct names. | Header box is "Site search", page box is "Search page". |
| Tick-box filters (show all, close games only, disagree only) put a 20 px box under its label; backfill resources labels were 17 px tall. | A label that wraps a tick box is a full tap-height row. Filter bar tick boxes sit beside their label. |
| Name links in table cells and lists (17 to 37 px) and standalone links (breadcrumb, "See upcoming picks", profile links) were under 44 px. | `a.link` alone in a cell or span, and the new `.link-tap` class, have tap height. Links inside sentences are left inline. |

Keyboard checks that passed: skip link first, logical tab order on the model
page, 3 px focus outline on every stop, drawer toggles open and close with
Enter and Space and keep `aria-expanded` in step, the navigation drawer closes
with Escape and returns focus to its button, the chart has a text name and its
numbers are in the table under it.

Known and accepted: the check boxes themselves are 20 px, but the label around
them is the 44 px target. The visually hidden skip link is 1 px until focused.
Disabled "Previous" and "Next" in pagination are exempt from contrast.

## Still to do by hand

These need hardware or a person, so they are not done here. Record each
finding as a `type:bug` issue; P0 blocks v1.0.

- [ ] Screen reader pass (VoiceOver or NVDA): a data table with a drawer
      (leaderboard at 360 px), the nav drawer, the ranking builder (add, remove
      and reorder a component), the weekly accuracy chart and its table.
- [ ] One real iPhone (Safari) and one real Android phone (Chrome): sign in,
      leaderboard sort and column picker, build and save a ranking, model
      page chart, copy of an invite link, rotate to landscape.
- [ ] Zoom to 200 percent and text size at the largest setting: no clipped text.
- [ ] Reduced motion and forced colours (Windows high contrast) still readable.
