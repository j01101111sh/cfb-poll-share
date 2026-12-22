# Hands-on accessibility and device check

A script for the parts of the QA pass that need a person, a screen reader or
real phone. The sandbox already did everything it can (see
[accessibility-qa.md](accessibility-qa.md)), so this should take about 45
minutes. Write down anything that fails and file it as a `type:bug` issue; P0
findings block 1.0. Findings go in [#432](https://github.com/j01101111sh/cfb-poll-share/issues/432).

## Before you start

You need a running instance with data, one account you own, one ranking you
own, and one locked model with graded weeks (the weekly accuracy chart only
appears when a model has graded games). A Codespace or a LAN address works for
the phones: set `APP_BASE_URL` to the address the phone will open
([codespaces.md](codespaces.md), [base-url.md](base-url.md)).

Optional first step on your computer: re-run the automated checks.
`QA_USER=... QA_PASSWORD=... QA_BASE=http://localhost:8000 node scripts/a11y_device_check.cjs`
(see the header of the script). It should print "No findings".

Mark each step **pass**, **fail** or **n/a**.

## 1. Screen reader on a computer (about 20 minutes)

Use NVDA with Firefox or Chrome on Windows, or VoiceOver (Cmd+F5) with Safari
on a Mac. Shrink the window to about 360 px wide for steps 1.2 and 1.3.

### 1.1 Page structure

On `/leaderboards/`:

1. Open the landmarks list (NVDA: `D`; VoiceOver: Rotor, Landmarks). Expect
   banner, Leaderboard type, Stat categories, main, contentinfo.
2. Open the headings list. Expect one level 1, "Team leaderboards".
3. Press `Tab` once from the top. Expect "Skip to content" first.

### 1.2 Data table with a drawer (leaderboard at 360 px)

1. Move to the table. Expect it to be announced with its name ("Team Total
   yards per game leaders") and its size.
2. Read across a row. Expect rank, then team, then the values, each with its
   column heading.
3. Tab to the small arrow button in a team cell. Expect "Show details for
   *Team*, button, collapsed".
4. Press Enter. Expect "expanded", and the hidden columns to be readable
   right after the row. Press Enter again to close it.
5. Tab to a column heading link and press Enter to sort. Expect the page to
   reload with the table first in the reading order, and a polite
   "Updating leaderboard" message at most once.

### 1.3 Navigation drawer

1. Tab to "Open menu" and press Enter. Expect the screen reader to say
   "Menu, dialog" and land on "Close menu".
2. Tab through the three links. Press `Escape`. Expect the drawer to close and
   focus to return to "Open menu".
3. Repeat with the account button ("Account" drawer).

### 1.4 Ranking builder

Edit a ranking you own (`/rankings/<slug>/edit/`).

1. The step links say which step is current. Each step's fields say their
   labels. On Stats, the "Add a stat" tab lists stats you can add.
2. In a stat row, change the weight with the number box. Expect the
   percentage next to it to change. Note whether it is announced; it is not a
   live region, and that is fine if the Top 25 preview below reports the
   change (step 4).
3. Use "Remove *stat*". Expect the page to reload with the stat gone and the
   status message readable.
4. The one-line preview (steps 1 to 3) and the Top 25 preview (Review) are
   polite live regions. Expect something short when they refresh, not all 25
   rows. If it reads all of them, file it
   (P2).
5. On `/rankings/new/manual/` add three teams, then use the up and down
   buttons. Expect each move to be announced ("*Team* moved to position 2 of
   3"). Then try dragging with the mouse: it is an extra, not required.

### 1.5 Weekly accuracy chart

On a locked model's page (`/models/<slug>/`), scroll to "Accuracy by week".

1. The chart is announced as an image with a text description, then you meet
   the table that carries the same numbers.
2. Read three rows of the table. Expect each row to say the week, games, and
   the model, Vegas and AP percentages.

## 2. Real iPhone (Safari) (about 10 minutes)

Turn on VoiceOver for the sub-steps marked VO (Settings, Accessibility).

1. Open the site and sign in. The keyboard must not zoom the page when you tap
   the user name or password field. (This was a bug: fields were 14 px. Fixed
   to 16 px in this PR.)
2. `/leaderboards/`: tap Offense, Defense. Change Season or Rank by and tap
   Apply: the page must not zoom or scroll sideways.
3. Tap a column heading to sort. Tap a team's small arrow to open and close
   its details.
4. Open "Columns". Pick a column, apply.
5. `/rankings/new/`: add stats, drag a weight slider with your thumb, save.
6. Open the saved ranking and tap Copy link (or select the link box). Paste it
   somewhere.
7. A model page with a chart: the chart fits the width; touch it to see a
   point. The table underneath still reads.
8. `/accounts/invites/` (staff): make an invite and copy its link.
9. Rotate to landscape on the leaderboard and the model page. Nothing may be
   hidden behind the notch or the home bar, and the header must not take more
   than about a quarter of the screen.
10. VO: swipe through the home page and the nav menu. Same as steps 1.1 and
    1.3.

## 3. Real Android phone (Chrome) (about 10 minutes)

Same list as the iPhone, with TalkBack for the VO steps. Also check:

1. The Back button closes the nav drawer first instead of leaving the page.
2. Pull-to-refresh does not break the leaderboard.
3. Settings, Display, Font size: set it to the largest. Open `/`, `/leaderboards/`
   and the builder. Nothing may be cut off or need sideways scrolling; the
   header may become two lines.

## 4. Display settings (about 5 minutes)

On any computer:

1. Browser zoom 200 percent at about 1280 px wide, then 400 percent (about 320
   px): no sideways scrolling and no clipped text on the pages above.
2. The operating system's reduced motion setting on: the drawer and row
   details still open and close, and the chart does not animate.
3. Windows contrast themes (Settings, Accessibility, Contrast themes), or
   Chrome DevTools, Rendering, Emulate "forced-colors: active": the current tab
   and current nav item are underlined and bold; buttons have a border; focus
   rings show; the table is readable; the chart still has its table.

## Report

Reply on #432 with the pass, fail or n/a for each numbered step, and file each
failure as its own `type:bug` issue. When every step is pass or n/a with a
reason, tick the boxes in [accessibility-qa.md](accessibility-qa.md) and
close #432.
