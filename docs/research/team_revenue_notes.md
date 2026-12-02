# team_revenue.csv - research notes (as of 2026-12-02)

79 rows: 75 per-team outlet estimates, 1 single-team 2026-season figure, 3 league-wide rows. Every row is labelled Reported. No on-record revenue statement by a team, owner or the league was found, and no operating-income figure was found in any source that could be opened, so `operating_income_usd` is blank throughout. Nothing was computed or interpolated; each number is the cell or sentence quoted in `quote`, converted from $ millions to dollars.

## How `year` is used
`year` is the LIST year for Sportico, Forbes and CNBC rows, so that a revenue row joins to the valuation row of the same outlet and year in `data/valuations.csv`. The revenue itself is for the PREVIOUS season (list 2026 = 2025 season, and so on); each note says so. Exceptions, which use the SEASON year: REV-GSV-ABC7-2026 (2026 season) and the three league-wide rows (2024 or 2025 season).

## What each outlet's number means

### Sportico (37 team rows; verified "data file")
Files fetched once each with User-Agent RISE-research/0.1, all HTTP 200:
- WNBAValuations2024.csv columns: `Rank, Team, 2024 Value, Revenue`
- WNBAValuations2025.csv columns: `Rank, Team, 2025 Value, 2024 Revenue, 2024 Value, 2023 Revenue`
- WNBAValuations2026.csv columns: `Rank, Team, 2026 Value, 2025 Revenue, 2025 Value, 2024 Revenue, 2024 Value, 2023 Revenue`

All values are in $ millions, one decimal. There is no revenue-multiple, operating-income or date column. The 2024 file's unlabelled "Revenue" equals the "2023 Revenue" column of the later files, so it is 2023-season revenue. The files do not state a method; they are Sportico's estimates. Seasons covered: 2023 (12 teams), 2024 (12 teams), 2025 (13 teams).
- Golden State shows `0` for 2024 Revenue, 2024 Value and 2023 Revenue (team had not played). Those zeros are placeholders, not published revenue, and were not turned into rows.
- The files carry no publication date, so `source_date` is blank on Sportico rows.

### Forbes (25 team rows; verified "page opened", via Forbes Brasil)
forbes.com was not fetched. forbes.com.br robots.txt was checked (only /wordpress/wp-admin/, /search/ and /?s= are disallowed) and two article pages were fetched once each.
- 2026 list (published 2026-05-11): 13 teams. Stated method: revenue figures "são estimados para a temporada de 2025 e arredondados para o US$ 1 milhão mais próximo. Jogos de playoffs foram excluídos". Portland and Toronto are omitted from the list. Forbes says it values the 13 teams at 12.5x average 2025 regular-season revenue, and Golden State at about 10x.
- 2025 list (Forbes Brasil page of 2025-12-17, the translated "most valuable women's sports teams 2025" list): 12 WNBA teams. Stated method: revenue estimates rounded to nearest $1M, reflect the 2024 season for the WNBA, playoff games excluded; the page says it reflects Forbes' 2025 WNBA valuation list. Golden State is omitted. The valuations on this page match the 12 existing RISE Forbes-2025 valuation rows exactly.
- So Forbes revenue EXCLUDES playoffs; Sportico's files do not say either way. This alone can explain part of the gap for playoff teams.

### CNBC (13 team rows; outlet "Other"; verified "search snippet only")
CNBC's Official WNBA Team Valuations 2026 (2026-05-04) gives revenue per team, "for the 2025 season". cnbc.com returned HTTP 403 to the research client, so no CNBC page was opened and the block was not worked around. The 13 values come from web-search result text for the per-team CNBC pages; the `source_url` is the CNBC page the snippet belongs to. Treat these as the weakest rows and re-check by hand before publishing. Portland and Toronto have a CNBC valuation but no revenue (first season 2026). CNBC reportedly also publishes EBITDA, but no EBITDA figure appeared in any snippet, so none is recorded. No CNBC 2025 list was found. RISE has no CNBC valuation rows, so these do not yield a same-outlet multiple.

### Other single rows
- REV-GSV-ABC7-2026: ABC7 News San Francisco (2026-10-14) says the Valkyries will "generate $100 million in annual revenue" this year. It is a threshold, not an exact figure, and is not attributed to a named executive; search results tie it to Sportico reporting. Not a Confirmed statement.

### League-wide
- 2025 season, Sportico: $410M ("estimated total of $410 million ... per Badenhausen", Bleacher Report 2026-05-01) versus $407M ("The 13 clubs generated $407 million in revenue, or $31 million per club", ESPN wire copy on abc7ny.com 2026-05-01). Both describe the same Sportico report. Both are in the CSV (the second with id suffix -ALT); pick one before loading.
- 2024 season, Sherwood News: "an estimated $200 million", restated by BNN Bloomberg 2025-05-09. Round figure, scope not stated.
- Not in the CSV because they are not a single revenue figure in scope:
  - Bloomberg, via Front Office Sports (2023-04-27): the WNBA "will pull in between $180 million to $200 million this year" (2023) - a range, so no integer was entered; and "league and team revenues were about $102 million in 2019" - outside 2022-2026.
  - WNBPA, via TSN (2026-02-23): the players' share of shared revenue for 2025 "amounted to about $16 million". This is a revenue-sharing payout, not league revenue; the union did not disclose total league revenue and the league declined to comment.
  - New York Post (via BNN Bloomberg): WNBA reportedly lost $40M in the 2024 season. A league loss from an unnamed-source report; left out of `operating_income_usd` because it is not a per-team or clearly defined operating-income figure.

## Conflicts between outlets (same season, different estimate)
2025 season (list year 2026), $ millions - Sportico / Forbes / CNBC (snippet):
- Golden State 78 / 78 / 78. But CNBC's Michael Ozanian said on NBC stations "Their revenue for the 2025 season was $73 million" (nbcchicago.com, 2026-05-04, page opened). Front Office Sports (2026-05-19) also says $78M.
- New York 43.2 / 43 / 43
- Indiana 52.6 / 58 / 50
- Las Vegas 27.5 / 34 / 33
- Seattle 29 / 28 / 28
- Phoenix 31.3 / 28 / 28
- Los Angeles 23.7 / 28 / 22
- Dallas 25.3 / 28 / 20
- Minnesota 24.9 / 21 / 23
- Chicago 20.8 / 30 / 21
- Connecticut 18.9 / 20 / 19
- Washington 18.9 / 18 / 17
- Atlanta 16 / 16 / 17
Largest disagreements: Chicago, Dallas, Indiana, Las Vegas, Los Angeles.

2024 season (list year 2025), $ millions - Sportico / Forbes: New York 32.8 / 25; Indiana 33.8 / 32; Las Vegas 21.6 / 22; Seattle 21 / 21; Phoenix 19.3 / 25; Minnesota 21.9 / 16; Los Angeles 17.3 / 16; Chicago 16.7 / 16; Washington 15.2 / 13; Dallas 15 / 15; Connecticut 16.2 / 14; Atlanta 11.9 / 11. Forbes excludes playoffs (New York and Minnesota played the 2024 Finals), which fits the two biggest gaps.

Valuation-side conflict worth knowing when computing multiples: Golden State 2026 is $850M at Sportico, $780M at Forbes and $1B at CNBC on the same $78M revenue.

## What has nothing public
- Portland Fire (T-POR) and Toronto Tempo (T-TOR): no revenue from any outlet (first season is 2026; every list reports the prior season).
- 2022 season, all teams: nothing found. Sportico's first WNBA list was 2024 (2023-season revenue); no 2022 or 2023 Sportico or Forbes WNBA list with per-team revenue was found.
- 2023 season: Sportico only (12 teams). No Forbes figure.
- 2026 season: nothing per team except the Golden State "$100 million" threshold. The 2027 lists will carry it.
- Golden State 2024 list year / 2025 Forbes list: no revenue (pre-launch; omitted by Forbes 2025).
- Operating income / EBITDA: none for any team or year in an openable source.
- On-record team, owner or league revenue statements: none found. Nothing in the table is Confirmed.
- CNBC 2025 list: not found.

## Sources not used
Per the brief, no fetches of wnba.com, nba.com, espn.com (an africa.espn.com search hit was not opened), team sites, basketball-reference or forbes.com; Wikipedia not used. athleticbusiness.com returned 403 and was not retried.
