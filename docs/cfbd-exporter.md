# CFBD web exporter survey (E14-19)

What the [CollegeFootballData exporter](https://collegefootballdata.com/exporter)
offers, and how `seed_dev_data --from-csv` maps it onto the syncs. Surveyed on
2026-12-08 by using the site signed out. How to use the importer is in
[`dev-seed.md`](dev-seed.md#5-seeding-from-the-cfbd-web-exporter-csvs).

## What the exporter is

The page's three first-step buttons ("Season metrics", "Team Trends", "Team
pages") sit over one list of about 70 **endpoint pages**, grouped by category
(Betting, Coaches, Conferences, Draft, Drives, Games, Metrics, Passing, Players,
Playoffs, Plays, Punting, Rankings, Ratings, Recruiting, Rushing, Stats, Teams,
Venues). Each page is a form for one REST API endpoint: the filters are the
endpoint's query parameters (the hint text is the API docs' text), and the
**Query** button shows a paged preview ("Data View") with an **Export** button.
Nested JSON is flattened into columns. A free account is not needed to query;
saved queries and bookmarks need a Patreon tier.

The exporter pages are shown in a script-rendered shell, and an advertisement
overlay can redirect a click to another site, so the survey drove the page with
scripts instead of clicks.

## Datasets the importer reads

One-row-per-what, columns as the Data View shows them, and the API field each
becomes. The importer ignores case, spaces, underscores and dashes in headers.

| Dataset (endpoint) | One row per | Columns | Gaps against the sync |
| --- | --- | --- | --- |
| Conferences (`/conferences`) | conference | Id, Name, ShortName, Abbreviation, Classification, MemberCount | none |
| Teams (`/teams`) | team | Id, School, Mascot, Abbreviation, AlternateNames, Conference, Division, Classification, Color, AlternateColor, Logos, Twitter, `Location ...` (Id, Name, City, State, Zip, CountryCode, Timezone, Latitude, Longitude, Elevation, Capacity, ConstructionYear, Grass, Dome) | no season column |
| Games (`/games`) | game | Id, Season, Week, SeasonType, StartDate, StartTimeTBD, Completed, NeutralSite, ConferenceGame, Attendance, VenueId, Venue, Home/Away + Id, Team, Classification, Conference, Points, LineScores, PostgameWinProbability, PregameElo, PostgameElo; ExcitementIndex, Highlights, Notes, `Playoff ...` | none (`Playoff ...` unused) |
| Games > Teams (`/games/teams`) | game, team, statistic | Game Id, Team, Conference, HomeAway, Points, Stat Category, Stat | **no team id**: taken from the Games CSV by game id and home/away |
| Games > Players (`/games/players`) | game, team, category, type, athlete | Game Id, Team, Conference, HomeAway, Points, Stat Category, Stat Type, Athlete, Stat | **no athlete id**: matched by exact team and name against Roster and Player Season CSVs, skipped if absent or ambiguous |
| Stats > Season (`/stats/season`) | team, statistic | Season, Team, Conference, StatName, StatValue | none |
| Stats > Season > Advanced | team | Season, Team, Conference, then `Offense ...` and `Defense ...` metrics, nested ones with spaces (`Offense FieldPosition AverageStart`) | none; the API's `totalOpportunies` typo is kept |
| Stats > Player > Season | player, category, type | Season, PlayerId, Player, Position, Team, Conference, Category, StatType, Stat | the page returns nothing until a category is set, so download per category |
| Roster (`/roster`) | player | Id, FirstName, LastName, Team, Weight, Height, Jersey, Year, Position, HomeCity, HomeState, HomeCountry, HomeLatitude, HomeLongitude, HomeCountyFIPS, RecruitIds | no season column (the filter defaults to 2025) |
| Rankings (`/rankings`) | poll, week, rank | Season, SeasonType, Week, Poll, Rank, School, Conference, FirstPlaceVotes, Points | **no team id**: taken from the Teams and Games CSVs by school name; `isFinal` missing |
| Betting (`/lines`) | game, provider | Id (game id), HomeTeam, HomeScore, AwayTeam, AwayScore, FormattedSpread, LineProvider, OverUnder, Spread, OpeningSpread, OpeningOverUnder, HomeMoneyline, AwayMoneyline | **no season, week, season type or team ids**: taken from the Games CSV by game id; a game it lacks is skipped. Spread keeps the API's home-perspective sign |
| Ratings > SP+ (`/ratings/sp`) | team | Year, Team, Conference, Rating, Ranking, SecondOrderWins, Sos, Offense ..., Defense ..., SpecialTeams Rating | only Rating and Ranking are used |
| Ratings > SRS | team | Year, Team, Conference, Division, Ranking, Rating | none |
| Ratings > Elo | team | Year, Team, Conference, Elo | the week filter defaults to the latest week |
| Ratings > FPI | team | Year, Team, Conference, Fpi, ResumeRanks ..., Efficiencies ... | only Fpi is used |

## Other datasets, not used

Coaches (four pages), Conferences > Changes and Affiliations, Draft (three),
Drives, Games > Media, Schedule, Records and Calendar, Metrics (predicted
points, PPA by team, game and player, win probability, field goal EP), Passing,
Punting and Rushing (plays, players and teams), Players (search, usage, season
overview, returning production, portal), Playoffs (three), Plays (four), Ratings
> Core and SP+ conferences and SRS expanded, Recruiting (three), Stats > Player
success, categories and game advanced and havoc, Teams > Season overview, FBS,
matchup, ATS and talent, Venues. Nothing in the sync uses them today. A file
from one of these is reported as "not a recognised exporter dataset".

## Open questions from the issue

- **Play-by-play**: the exporter has a Plays page. Nothing in the sync uses it,
  so it is not imported.
- **Rosters and player season stats**: both are offered, as player-level rows.
- **Polls and lines**: both are offered. Lines have one row per provider; the
  providers seen were Bovada and DraftKings (with the others the API returns).
- **Row limits**: *not verified.* The preview pages ten rows at a time and shows
  no total. We did not press Export, so we do not know whether the CSV is capped
  or what the cap is. The Plays > Stats page says its result is "limited to
  2,000 records". If a download looks short, filter by week or team.

## Not verified

- **The downloaded CSV.** We read the Data View's column headers and rows, not a
  downloaded file. The importer ignores case and spacing in headers so small
  differences are tolerated, but the first real download may reveal others.
  Please run the importer on a real download and report anything it rejects.
- **Quota.** The exporter ran signed out, with no key of ours. Whether it counts
  against a signed-in user's 1,000-a-month allowance is not known. The importer
  itself makes no CFBD calls and never touches the network.
- **Athlete ids.** The importer assumes the roster and player-season ids are the
  same numbers as the box-score athletes' ids, as in the API.
- **Terms.** See [`dev-seed.md`](dev-seed.md#the-terms): treated as API data,
  not confirmed with CFBD.
