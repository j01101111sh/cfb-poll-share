# Recorded CFBD responses

Each `.json` file here is the body of one CollegeFootballData API response.
Tests load them by file name without the suffix, through the `cfbd_fixture`
pytest fixture or `core.tests.support.cfbd_fixtures.load_cfbd_fixture`.

## Adding a recording

1. Make the request once outside the test suite, with your own API key, for
   example `curl -H "Authorization: Bearer $CFBD_API_KEY" "https://api.collegefootballdata.com/games?year=2025&week=1"`.
   Each call counts against the 1,000-a-month free tier.
2. Trim the body to the few records the test needs, keeping CFBD's field names
   and types exactly.
3. Save it as `<endpoint>_<what>.json`, for example `games_2025_week1.json`.
4. Never include the API key or any request headers in the file.

## Files

- `games_example.json`: two games in the shape of `GET /games`, with made-up
  teams and IDs. One is finished and one has not been played. It exists to test
  the loader; real client tests should add their own recordings.
