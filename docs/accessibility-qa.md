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

## Second pass in the sandbox (E13-11, 2026-12-08)

Method: the same dev server and demo data, then, with Playwright and Chromium:
the accessibility tree (ARIA snapshot) of the leaderboard, ranking builder,
manual ranking builder, gallery, ranking results and model page; iPhone 15
and Pixel 7 emulation (touch, portrait and landscape); 320 px and 640 px wide
for 400 and 200 percent zoom; 150 and 200 percent text size; reduced motion;
and forced colours. The tree showed names, roles, states, landmarks and table
headers as expected (no unnamed buttons, links or fields, one h1 per page, no
heading skips, every `aria-expanded` has a target).

| Finding | Fix |
| --- | --- |
| Fields inherited 14 px text. iOS Safari zooms the page when a field under 16 px gets focus. | Form controls are 16 px; the permalink box too. |
| Opening the navigation drawer left focus on the menu button, so a screen reader user was not told it opened. | The close button is `autofocus`, so focus moves into the dialog. |
| At 200 percent text the header was a fixed 64 px: the site name overflowed and the account button was pushed off screen. | `min-h-16` and wrapping. |
| At 200 percent text the builder weight row, home page, ops dashboard and a long stat key on the ranking page scrolled sideways. | Wrapping rows, one-column grids, `overflow-wrap: anywhere` on paragraphs. |
| Forced colours: the current tab and the primary button lost the fill that marked them. | Border on `.btn`, bold underline on `aria-current`. |
| Transitions ran even with reduced motion on. | Transitions and smooth scroll are turned off for `prefers-reduced-motion`. |

`scripts/a11y_device_check.cjs` repeats the device and display checks. Before
the fixes it reported 80 findings; after, none.

Limits: Chromium stands in for Safari and the engines on real phones, and a
tree dump is not a screen reader. Safari's own layout, VoiceOver, TalkBack and
NVDA output, real touch and the notch have to be checked on the real thing.
Use [accessibility-hands-on.md](accessibility-hands-on.md).

## Still to do by hand

Step by step: [accessibility-hands-on.md](accessibility-hands-on.md). These need hardware or a person, so they are not done here. Record each
finding as a `type:bug` issue; P0 blocks v1.0.

- [ ] Screen reader pass (VoiceOver or NVDA): a data table with a drawer
      (leaderboard at 360 px), the nav drawer, the ranking builder (add and
      remove a stat, change a weight; reorder on the hand-ordered builder), the weekly accuracy chart and its table.
- [ ] One real iPhone (Safari) and one real Android phone (Chrome): sign in,
      leaderboard sort and column picker, build and save a ranking, model
      page chart, copy of an invite link, rotate to landscape.
- [ ] Zoom to 200 percent and text size at the largest setting: no clipped text.
- [ ] Reduced motion and forced colours (Windows high contrast) still readable.
