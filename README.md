# RISE Terminal: WNBA prototype (internal, non-public)

A local app for browsing WNBA **business** data: teams, owners, deals, valuations, arenas, athletes, athlete deals, fan interest and sponsor activation. It also has a cross-industry dashboard, athlete value **ESTIMATE ranges**, and an **activation planner** with Markdown/PDF export. **Every number shows its source link and a label** (Confirmed / Reported / ESTIMATE).

> For information only. Not financial, investment, or legal advice.

## Hard rules
- **Data is entered by hand from public sources.** No scraping.
- Do **not** scrape wnba.com, stats.wnba.com, team sites, ESPN, Basketball-Reference or ticket sites.
- Do **not** use wehoop/sportsdataverse or Kaggle data. **No game stats.**
- Only two automated pulls are allowed, both from official APIs: Wikipedia pageviews (Wikimedia, CC0) and SEC EDGAR lookups.
- A row without a `source_url` and `label` is **rejected**. A blank `value_usd` **stays blank**. Nothing is guessed or filled in.

## Setup (once)
```bash
cd rise_terminal
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

## Run
**Easiest on a Mac:** double-click **Start RISE.command** in this folder. The first time, right-click it and choose Open (macOS asks once because the file was downloaded). It installs what it needs on first run and opens the app in your browser.

**Updates:** when you get an update `.zip`, open **Data → Install update** in the app and choose the file. Replaced files are backed up in `backups/`.

Or from a terminal:
```bash
python scripts/load_data.py        # build rise.db from the CSVs and list any rejected rows
streamlit run app.py               # open http://localhost:8501
```
The app also has a **Reload data from CSVs** button in the sidebar.

## How to add data
**Easiest: in the app.** Open **Data → Add or edit data**, pick a table, type into the grid, and click **Check and save**. Rows that break a rule are listed and nothing is saved until they're fixed. The same page has a button to remove all EXAMPLE rows. Add teams before owners and deals, and athletes before athlete deals.

**Or in a spreadsheet:**
1. Open a CSV from `data/` in Google Sheets (File → Import → Upload), or edit it in any spreadsheet app.
2. Add rows. **Don't rename or reorder the header row.**
3. File → Download → **CSV**, then save it back to `data/` under the **same file name**.
4. Run `python scripts/load_data.py` (or click Reload in the app).
5. Check the output, or the **Data checks** tab, for rejected rows. Fix them and reload.

### Columns every data row has
| Column | Meaning |
|---|---|
| `id` | Unique id you choose, e.g. `T-CHI`, `D-0001`. Ids starting with `EX-` are EXAMPLE rows |
| `as_of_date` | Date the fact was true (YYYY-MM-DD) |
| `source_url` | **Required.** Link to where you found it |
| `source_date` | Date the source was published (YYYY-MM-DD) |
| `label` | **Required.** `Confirmed`, `Reported`, or `ESTIMATE` (exact spelling) |
| `note` | Anything useful: caveats, conflicting reports |

### Labels
- **Confirmed:** from a primary source (team/league release, filing, official API).
- **Reported:** from credible media, not confirmed by the parties.
- **ESTIMATE:** our own estimate. Explain the method in `note`.

### Tables (one CSV each in `data/`)
| File | Value columns |
|---|---|
| `teams.csv` | name, city, league, start_year, status (`active` / `expansion`), official_site |
| `owners.csv` | team_id, owner_or_group, role, stake_note, other_holdings (`League: Name; League: Name`) |
| `deals.csv` | team_id **or** league, partner, **industry**, category (optional detail), deal_type, value_usd (blank if undisclosed), start_date, term |
| `athletes.csv` | name, team_id, position, salary_usd (**optional; only with label `Reported`**), social_followers |
| `athlete_deals.csv` | athlete_id, brand, **industry**, deal_type, value_usd (blank if undisclosed), start_date |
| `athlete_cited_values.csv` | athlete_id, outlet, metric (e.g. `endorsement earnings (annual)`), value_usd: a value a media outlet published |
| `local_partners.csv` | name, city, type, focus_area, industry (optional), contact_url (**public website only**) |
| `athlete_city_ties.csv` | athlete_id, city, tie_type (`hometown` / `college` / `current team` / `past team`) |
| `events.csv` | name, city, date, type (`WNBA game` / `All-Star` / `festival` / `community event`), venue |
| `expansion.csv` | city, league, status (`rumored` / `bidding` / `awarded` / `launched` / `withdrawn`), team_id, team_name, ownership_group, expansion_fee_usd (blank if undisclosed), announced_date, target_season, arena |
| `news_items.csv` | date, headline, category (`deal` / `ownership` / `expansion` / `valuation` / `media` / `athlete` / `other`), entity_type, entity, summary (your own one line, never pasted article text) |
| `valuations.csv` | team_id, outlet (`Sportico` / `Forbes`), year, value_usd |
| `arenas.csv` | team_id, arena_name, naming_rights_partner, owner_entity |
| `fan_interest.csv` | entity, metric (e.g. `wikipedia_pageviews`), date, value |
| `activation_metrics.csv` | deal_id, goal, metric, result (blank until known), renew_decision (blank until known) |
| `sources.csv` | url, publisher, date, type (`official` / `filing` / `news` / `api`), note |

### Validation (rows that break a rule are rejected, never fixed silently)
- `source_url` must be a real `http(s)` link, and `label` must be one of the three labels.
- Dates must be `YYYY-MM-DD`.
- Money must be a plain number: `250000000` or `$250,000,000` are fine; `250M` and `1.2B` are rejected.
- `team_id` / `deal_id` must match an existing row.
- `status`, `outlet`, `type`, `tie_type` and `industry` must use the allowed values.
- **industry** is one of: `healthcare`, `fashion`, `beauty`, `tech`, `finance`, `food & beverage`, `auto`, `other` (any capitalization; stored lowercase).
- **salary_usd** may only be filled when the row's label is `Reported`.
- **Planner tables** (`local_partners`, `athlete_city_ties`, `events`) and `expansion` need `as_of_date`. Planner tables and `news_items` and reject any email address or phone number in any field. `contact_url` must be a public `http(s)` website, never `mailto:` or `tel:`.
- Ids must be unique per table.
- EXAMPLE rows (`EX-` ids) must say "EXAMPLE" in the note.

Rejected rows are listed in the terminal output, in `data/_rejected_rows.csv`, and in the app's **Data checks** tab.

### EXAMPLE rows
Each CSV ships with 2–3 **fictional** EXAMPLE rows (e.g. "Example City Comets", example.com links) so you can see the app working. Hide them with the sidebar toggle, run `python scripts/load_data.py --exclude-examples`, or delete them once real data is in.

## The app
The layout is a data-terminal style: a navy sidebar with grouped pages (Overview, Profiles, Deals, Valuations, Market, Tools, Data), a search bar at the top that jumps to a team or athlete profile, a Dashboard home page, and profile pages with key numbers and tabs. Filters sit in the sidebar under **Filters**. Colors live in `.streamlit/config.toml`.

- **Pages:** Dashboard, Team profile, Athlete profile, Add or edit data, plus: Teams, Owners, Deals, Valuations, Valuation gaps, Arenas, Athletes, Athlete deals, Athlete value, Industries, Planner, Price checker, Brand fit, Owner map, Expansion, News, Ask RISE, Reports, Fan interest, Activation, Team detail, Sources, Data checks
- **Filters (sidebar):** team, label, as-of date range, league-wide deals on/off, EXAMPLE rows on/off
- **Valuation gaps:** a chart and table of team-years where **both** Sportico and Forbes published a value, sorted by how far apart they are
- **Athlete value:** an **ESTIMATE range** per athlete, never a single "true worth" number (details below)
- **Industries:** deal counts and **disclosed** spending by industry, by team × industry and by athlete × industry. Undisclosed deals are counted but never valued.
- **Planner:** pick a city, goal, industry and optional event to get a suggested activation plan (details below)
- **Team detail:** one page per team with owners, deals, valuations, arena and a fan-interest chart. Use the team's exact name as `entity` in `fan_interest.csv`.

## Athlete value (ESTIMATE ranges only)
Every result is a **range labeled ESTIMATE** with all inputs shown. Four separate methods each give an annual commercial-value range:

| Method | How |
|---|---|
| cited_media | min–max of the off-court / endorsement earnings in `athlete_cited_values.csv` for the most recent period (no multipliers). Other cited figures are shown but not used |
| deals | disclosed `athlete_deals` values + undisclosed deals × `usd_per_undisclosed_deal` |
| social | `social_followers` × `usd_per_follower` |
| attention | average daily Wikipedia pageviews × 365 × `usd_per_pageview` (matched where `fan_interest.entity` = the athlete's exact name) |

- **Wide range** = lowest method low to highest method high. **Core range** = median of the lows to median of the highs.
- A method is skipped when its inputs are missing. Nothing is filled in.
- The multipliers live in `data/athlete_value_assumptions.csv`, each with its source in the note. Followers and undisclosed deals use published benchmarks (they are derived and tend to understate star athletes). The pageview method is **switched off** (low and high are 0) because no credible source prices a pageview; set your own sourced low and high to switch it on. You can also adjust any multiplier for one session in the app.

## Activation planner
Pick a **city**, a **goal** (awareness / signups / sales / community impact), an **industry** and an optional **event**. You get:
- **Athletes:** anyone with a tie to the city in `athlete_city_ties.csv` or on a team based there, ranked by tie strength (hometown/current team 3, college 2, past team 1) plus up to 3 for existing deals in the chosen industry. Existing same-industry deals are flagged "check exclusivity."
- **Local partners by type:** only partners recorded in that city, ranked by whether their type fits the goal and whether their industry matches.
- **Events:** events in that city. The selected event comes first, then upcoming ones; past events are marked "for reference."
- **Measurement checklist:** goal, metric, how to track it, and a renew/drop rule. **Targets are left as `____`** for you to fill in.
- Every suggestion shows **why** it was picked, plus its **label** and **source**.
- **Export:** "Download brief" gives a Markdown file or a **one-page PDF**.

The planner never invents partners, athletes or events. If a city has no data, it says what to add.

## Other pages
- **Athlete value trend:** the same ESTIMATE range recomputed at each month-end, using only inputs dated on or before that month. For follower history, add `fan_interest` rows with metric `social_followers` and the athlete's exact name as `entity`.
- **Price checker:** pick a deal kind, industry and deal type. It lists comparable deals **with a cited value** and their low–high range (plus the middle half when there are 4 or more). With no comparables it shows nothing. Values are as cited, not adjusted.
- **Brand fit:** ranks athletes, teams and events for an industry, city and goal. Score = city points × weight + industry points × weight + reach points × weight; the weights per goal are in `rise/brandfit.py` and shown on the page, with the reasons for every row.
- **Owner map:** a network of owners, teams, leagues and other holdings, plus a table of owners linked to more than one team or holding. Dashed lines are not Confirmed.
- **Expansion:** one row per city from `expansion.csv`, with a timeline by target season and related news. Add Cleveland, Detroit, Philadelphia and future cities there, each with its source.
- **News:** RISE checks the feeds by itself when it starts and then at most every 3 hours; you can also click **Get latest news** to pull WNBA headlines from the RSS feeds listed in `data/news_feeds.csv` (headline, date and link only; never article text). Topics and names are tagged automatically from the headline, so some tags will be off. Google News is an optional broader feed (its terms are for personal use). Posts from X need X's paid API: set `RISE_X_BEARER_TOKEN` and list verified accounts in `data/x_accounts.csv` (this part is untested). The page also has a watchlist for alerts, and **What changed since**: every row dated on or after a day you pick. This uses the dates in the CSVs; it is not an edit history.
- **Ask RISE:** a question box that answers only from the database, with sources. It matches names (teams, athletes, owners, cities, industries) and topics (owners, deals, valuation, arena, expansion, news, salary, followers, events, partners). If the data isn't there it says so. For an athlete's "worth" it returns the ESTIMATE range, never one number. To add an AI model later, set `RISE_LLM_API_KEY` and fill in `llm_phrase()` in `rise/ask.py`; the model may only rephrase facts already pulled from the database.
- **Reports:** one-page Markdown or PDF briefs for a team, an athlete or a city.
- Every page ends with: "For information only. Not financial, investment, or legal advice."

## Scripts

### Wikipedia pageviews → `fan_interest.csv`
```bash
# 1) list articles in data/wikipedia_titles.csv (entity,article_title)
#    use the team's exact name as entity so it shows on the Team detail page
# 2) pull (default: last 30 days)
python scripts/fetch_wikipedia_pageviews.py --contact you@yourdomain.com
python scripts/fetch_wikipedia_pageviews.py --contact you@yourdomain.com --start 2026-10-01 --end 2026-10-31
python scripts/fetch_wikipedia_pageviews.py --contact you@yourdomain.com --dry-run
python scripts/load_data.py
```
- Wikimedia requires a descriptive User-Agent with contact info, so `--contact` (or the `RISE_CONTACT` env var) is required.
- Requests go one at a time with a pause between them. On HTTP 429 the script waits as long as the server's `Retry-After` header says.
- Rows are labeled `Confirmed`, link to the exact API call, and re-running updates days instead of duplicating them.

### SEC EDGAR lookup (optional, research only)
```bash
export RISE_SEC_USER_AGENT="RISE Research you@yourdomain.com"
python scripts/sec_edgar_lookup.py --company "Athletes Unlimited"          # full-text search, Form D / D/A by default
python scripts/sec_edgar_lookup.py --cik 0001234567 --forms D,D/A,8-K
python scripts/sec_edgar_lookup.py --cik 0001234567 --csv data/_sec_candidates.csv
```
- The SEC requires a User-Agent with a name and email. The script stays under the SEC's 10 requests/second limit and retries on 429/503.
- It **never writes to the database.** Review the filings, then add what's relevant to `deals.csv` / `sources.csv` by hand.

## Tests
```bash
python -m pytest
```

## Moving to Postgres later
`schema.sql` uses only portable types (TEXT ids, NUMERIC money, TEXT ISO dates, CHECK constraints), so it runs on Postgres/Supabase as is. Point the loader at Postgres instead of SQLite (swap `sqlite3` for `psycopg` in `rise/load.py`) and keep the CSVs as the source of truth.

## Files
```
rise_terminal/
  app.py                     Streamlit app
  schema.sql                 database schema (SQLite now, Postgres-ready)
  rise/tables.py             table definitions (single source of truth)
  rise/validate.py           row rules
  rise/load.py               CSV → database loader
  rise/athlete_value.py      ESTIMATE range methods
  rise/planner.py            activation planner logic
  rise/brief.py              planner brief: Markdown / one-page PDF
  rise/pricing.py            deal price checker (comparables)
  rise/brandfit.py           brand fit score
  rise/ownermap.py           owner and investor network
  rise/changes.py            what changed since, watchlist
  rise/ask.py                Ask RISE (database-only answers, LLM stub)
  rise/reports.py            team / athlete / city briefs
  scripts/load_data.py
  scripts/fetch_wikipedia_pageviews.py
  scripts/sec_edgar_lookup.py
  data/*.csv                 one CSV per table (edit these)
  data/wikipedia_titles.csv  articles to track
  data/athlete_value_assumptions.csv   multipliers, each with its source
  tests/                     validation tests
```

## Cities, pageviews and X (added later)

- **Cities.** Local partners and events now cover every WNBA market plus Portland, Toronto and Houston. Cities are matched by market name (`rise/markets.py`): Brooklyn counts as New York, College Park as Atlanta, and the Wings' Arlington as Dallas. The CSV rows keep the exact city they were entered with.
- **Fan interest.** The Fan interest page shows daily Wikipedia pageviews for each team and athlete (official Wikimedia data). Use **Update pageviews** on that page to pull newer days. Articles are listed in `data/wikipedia_titles.csv`.
- **X (Twitter).** News > Posts from X. Paste an X API Bearer Token there to switch it on; it is saved in `.rise_x_key` on this computer only. X charges per post read. This connection has not been tested with a live key.

## Layout and look

Navy and gold. Text is set in Montserrat; the RISE mark in the corner is Playfair Display Bold capitals (stored as shapes, so it shows offline). A bar across the top holds the menu, and sections with several pages show them as rounded tabs. Colours live in `.streamlit/config.toml` and the style block near the top of `app.py`.

The home page has two moving strips. MARKET shows each team's latest published value and who fans are looking up. NEWS shows the latest headlines. The page re-reads the data every 2 minutes and checks the news feeds every 15 minutes while it is open. Team values and fan views only change when their sources publish new figures.

## Find sponsors and Who to follow

- **Campaign tools > Find sponsors** scores brands to research for a team or an athlete (`rise/sponsors.py`). Every brand already has a deal on record somewhere in RISE. The score is out of 12 and each point comes from one indicator shown on the page: open category (3), already works with your athletes or your team (2), reach across teams and athletes (up to 3), league partner (1), a published deal price (1), a deal in the last 18 months (1), named in a headline in the last 180 days (1). The page also shows the team's or athlete's own key numbers to pitch with. It cannot see exclusivity clauses or budgets.
- **Campaign tools > Who to follow** lists public accounts from `data/x_accounts.csv` (handle, name, category, note) and each team's official website. RISE does not collect personal contact details.

## Team badges and logos

Each team shows a badge: its abbreviation on its main colour (`rise/brand.py`). Official logos are trademarks, so RISE does not download them. If you have permission to use a logo, create a folder called `logos` next to `app.py` and save the file under the team's abbreviation, for example `logos/CHI.png`. The app then shows the logo instead of the badge. Abbreviations: ATL, CHI, CON, DAL, GSV, IND, LVA, LAS, MIN, NYL, PHX, SEA, WAS, POR, TOR.

The list pages (All teams, All athletes, Owners, Arenas, Valuations, Deals, Athlete deals) show cards and charts. Each has a "Show as a table" section at the bottom for the full rows.

## Influencers and campaign results

- **Campaign tools > Who to follow** has four tabs: influencers and creators (`data/influencers.csv`), the athletes already in RISE, league, team and reporter accounts (`data/x_accounts.csv`), and official team websites. A follower count is shown only when a published source states it; otherwise it is left blank. Social platforms are not scraped.
- **Campaign tools > Campaign results** compares what leagues, teams, athletes and brands did and the results they published (`data/campaign_results.csv`, one row per published result). Most figures are reported by the brand or its agency and are measured in different ways, so comparisons are a guide. No source publishes a true success rate and RISE does not invent one.

## What updates by itself

While the home page is open: the news feeds are checked every 5 minutes, and Wikipedia views are fetched for any missing days (Wikipedia publishes one count per article per day). Both run in the background. Team valuations change only when Sportico or Forbes publish.

## Brand

Colours: light white #ede5e0, light yellow #edca85, gold #e2b354, light blue #b9d1f0, navy #3a4a68 (panel and border shades are tints of the navy). Main titles use Playfair Display; everything else uses Montserrat. The corner shows the RISE. wordmark; to use other artwork, save it as `logos/RISE.png` or `logos/RISE.svg`.

## No spreadsheets on the viewer pages

Viewer pages show cards, charts and short explanations. Fields with no data are left out, so nothing appears blank. Each page has a "Download this data (CSV)" button for the raw rows. The only editable grid is under Data > Add or edit data.

New data files: `data/arena_facts.csv` (size, other tenants, other events, crowds; click an arena on Teams > Arenas), `data/tv_audiences.csv` (published TV audiences for broadcasts), and platform follower figures inside `data/fan_interest.csv` (metrics `instagram_followers`, `tiktok_followers`, `x_followers`, `total_followers`). An athlete with no follower count on her own row uses the latest published Instagram figure for the value estimate.

Industries now include media & broadcasting, sporting goods, collectibles, retail, consumer goods, gaming & fantasy, professional services, sports leagues and travel, so nothing on record is filed under "other".

News cards show the picture a feed supplies with each item. When a feed supplies none, the card shows the publisher's name.

## Photos and logos

- **Athletes and teams:** the first time RISE opens with an internet connection it asks Wikipedia which picture sits on each team's and athlete's page and saves the links in `data/images.csv`. Pictures are shown by link; nothing is downloaded. Team logos are trademarks of the teams and the league: fine for an internal demo, but get permission before any public or commercial use. A file in `logos/` (for example `logos/CHI.png`) always wins. Delete `data/images.csv` to go back to initials and colour badges.
- **Brands:** `data/brand_domains.csv` lists each brand's website, and the logo shown is that site's own icon. Add a row for any brand that shows initials.

## This round

Deals pages say they cover brand and sponsorship deals, not investments. Price checker and Activation results are off the menu (the code is still there). The planner has a Trends tab (`data/trends.csv`) and a Measurement tool. Brand fit shows 0 to 100 score bars. Who to follow is now Influencers. One-page reports open as dashboards.

## Shared web page

`index.html` runs RISE in a visitor's browser (no server), for sharing a link. It is view-only: the Data section and the Reload button are hidden, and it shows the data in this repository as of the last push. With GitHub Pages switched on for this repository (Settings > Pages > Deploy from a branch > main, / root) the address is `https://thevc3477.github.io/rise-terminal/`. The empty `.nojekyll` file is needed so GitHub serves `rise/__init__.py`.
