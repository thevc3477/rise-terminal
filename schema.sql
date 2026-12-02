-- RISE WNBA prototype schema.
-- Written to run on SQLite today and Postgres later with no changes:
--   * TEXT ids (no autoincrement), NUMERIC money, TEXT ISO dates (YYYY-MM-DD)
--   * CHECK constraints for labels and enums
-- Every data row carries: as_of_date, source_url, source_date, label, note.

DROP VIEW IF EXISTS athlete_value_inputs;
DROP TABLE IF EXISTS arena_facts;
DROP TABLE IF EXISTS tv_audiences;
DROP TABLE IF EXISTS trends;
DROP TABLE IF EXISTS influencers;
DROP TABLE IF EXISTS campaign_results;
DROP TABLE IF EXISTS expansion;
DROP TABLE IF EXISTS news_items;
DROP TABLE IF EXISTS athlete_city_ties;
DROP TABLE IF EXISTS local_partners;
DROP TABLE IF EXISTS events;
DROP TABLE IF EXISTS athlete_cited_values;
DROP TABLE IF EXISTS athlete_deals;
DROP TABLE IF EXISTS athletes;
DROP TABLE IF EXISTS activation_metrics;
DROP TABLE IF EXISTS fan_interest;
DROP TABLE IF EXISTS arenas;
DROP TABLE IF EXISTS event_bids;
DROP TABLE IF EXISTS transactions;
DROP TABLE IF EXISTS team_revenue;
DROP TABLE IF EXISTS valuations;
DROP TABLE IF EXISTS deals;
DROP TABLE IF EXISTS owners;
DROP TABLE IF EXISTS teams;
DROP TABLE IF EXISTS sources;

CREATE TABLE sources (
  id        TEXT PRIMARY KEY,
  url       TEXT NOT NULL,
  publisher TEXT,
  date      TEXT,
  type      TEXT NOT NULL CHECK (type IN ('official','filing','news','api')),
  note      TEXT
);

CREATE TABLE teams (
  id            TEXT PRIMARY KEY,
  name          TEXT NOT NULL,
  city          TEXT,
  league        TEXT NOT NULL,
  start_year    INTEGER,
  status        TEXT NOT NULL CHECK (status IN ('active','expansion')),
  official_site TEXT,
  as_of_date    TEXT,
  source_url    TEXT NOT NULL,
  source_date   TEXT,
  label         TEXT NOT NULL CHECK (label IN ('Confirmed','Reported','Rumor','ESTIMATE')),
  note          TEXT
);

CREATE TABLE owners (
  id             TEXT PRIMARY KEY,
  team_id        TEXT NOT NULL REFERENCES teams(id),
  owner_or_group TEXT NOT NULL,
  role           TEXT,
  stake_note     TEXT,
  other_holdings TEXT,           -- 'League: Name; League: Name'
  as_of_date     TEXT,
  source_url     TEXT NOT NULL,
  source_date    TEXT,
  label          TEXT NOT NULL CHECK (label IN ('Confirmed','Reported','Rumor','ESTIMATE')),
  note           TEXT
);

CREATE TABLE deals (
  id          TEXT PRIMARY KEY,
  team_id     TEXT REFERENCES teams(id),
  league      TEXT,
  partner     TEXT NOT NULL,
  industry    TEXT NOT NULL CHECK (industry IN ('healthcare','fashion','beauty','tech','finance',
                                                'food & beverage','auto','media & broadcasting','sporting goods','collectibles','retail','consumer goods','gaming & fantasy','professional services','sports leagues','travel','other')),
  category    TEXT,               -- optional free-text detail, e.g. 'regional bank'
  deal_type   TEXT NOT NULL,
  value_usd   NUMERIC,            -- NULL when not disclosed; never filled in
  start_date  TEXT,
  term        TEXT,
  as_of_date  TEXT,
  source_url  TEXT NOT NULL,
  source_date TEXT,
  label       TEXT NOT NULL CHECK (label IN ('Confirmed','Reported','Rumor','ESTIMATE')),
  note        TEXT,
  CHECK (team_id IS NOT NULL OR league IS NOT NULL)
);

CREATE TABLE valuations (
  id          TEXT PRIMARY KEY,
  team_id     TEXT NOT NULL REFERENCES teams(id),
  outlet      TEXT NOT NULL CHECK (outlet IN ('Sportico','Forbes')),
  year        INTEGER NOT NULL,
  value_usd   NUMERIC,            -- NULL when not published; never filled in
  as_of_date  TEXT,
  source_url  TEXT NOT NULL,
  source_date TEXT,
  label       TEXT NOT NULL CHECK (label IN ('Confirmed','Reported','Rumor','ESTIMATE')),
  note        TEXT
);

CREATE TABLE transactions (
  id          TEXT PRIMARY KEY,
  team_id     TEXT REFERENCES teams(id),      -- blank for an expansion team RISE does not track yet
  date        TEXT NOT NULL,
  deal_type   TEXT NOT NULL,
  buyer       TEXT NOT NULL,
  seller      TEXT,
  stake_pct   NUMERIC,            -- NULL when not published; never filled in
  price_usd   NUMERIC,
  implied_valuation_usd NUMERIC,  -- only when the source itself states a valuation
  valuation_basis TEXT,
  co_investors TEXT,
  control     TEXT,
  status      TEXT NOT NULL,
  scope       TEXT,               -- 'combined with NBA team' when the figures cover an NBA team too
  as_of_date  TEXT,
  source_url  TEXT NOT NULL,
  source_date TEXT,
  label       TEXT NOT NULL CHECK (label IN ('Confirmed','Reported','Rumor','ESTIMATE')),
  note        TEXT
);

CREATE TABLE event_bids (
  id          TEXT PRIMARY KEY,
  event       TEXT NOT NULL,
  event_year  INTEGER,
  who         TEXT NOT NULL,
  who_type    TEXT NOT NULL,
  place       TEXT,
  what        TEXT NOT NULL,
  amount_usd  NUMERIC,            -- only when the source states a US dollar figure
  amount_text TEXT,               -- the amount as stated when it is a range or another currency
  status      TEXT NOT NULL,
  as_of_date  TEXT,
  source_url  TEXT NOT NULL,
  source_date TEXT,
  label       TEXT NOT NULL CHECK (label IN ('Confirmed','Reported','Rumor','ESTIMATE')),
  note        TEXT
);

CREATE TABLE team_revenue (
  id          TEXT PRIMARY KEY,
  team_id     TEXT REFERENCES teams(id),      -- blank = league-wide
  outlet      TEXT NOT NULL,
  year        INTEGER NOT NULL,
  revenue_usd NUMERIC,
  operating_income_usd NUMERIC,
  as_of_date  TEXT,
  source_url  TEXT NOT NULL,
  source_date TEXT,
  label       TEXT NOT NULL CHECK (label IN ('Confirmed','Reported','Rumor','ESTIMATE')),
  note        TEXT
);

CREATE TABLE arenas (
  id                    TEXT PRIMARY KEY,
  team_id               TEXT NOT NULL REFERENCES teams(id),
  arena_name            TEXT NOT NULL,
  naming_rights_partner TEXT,
  owner_entity          TEXT,
  as_of_date            TEXT,
  source_url            TEXT NOT NULL,
  source_date           TEXT,
  label                 TEXT NOT NULL CHECK (label IN ('Confirmed','Reported','Rumor','ESTIMATE')),
  note                  TEXT
);

CREATE TABLE fan_interest (
  id          TEXT PRIMARY KEY,
  entity      TEXT NOT NULL,
  metric      TEXT NOT NULL,
  date        TEXT NOT NULL,
  value       NUMERIC,
  as_of_date  TEXT,
  source_url  TEXT NOT NULL,
  source_date TEXT,
  label       TEXT NOT NULL CHECK (label IN ('Confirmed','Reported','Rumor','ESTIMATE')),
  note        TEXT
);

CREATE TABLE activation_metrics (
  id             TEXT PRIMARY KEY,
  deal_id        TEXT NOT NULL REFERENCES deals(id),
  goal           TEXT,
  metric         TEXT NOT NULL,
  result         TEXT,           -- NULL until known
  renew_decision TEXT,           -- NULL until known
  as_of_date     TEXT,
  source_url     TEXT NOT NULL,
  source_date    TEXT,
  label          TEXT NOT NULL CHECK (label IN ('Confirmed','Reported','Rumor','ESTIMATE')),
  note           TEXT
);

CREATE TABLE athletes (
  id               TEXT PRIMARY KEY,
  name             TEXT NOT NULL,
  team_id          TEXT REFERENCES teams(id),
  position         TEXT,
  salary_usd       NUMERIC,       -- optional; only from a Reported source (label must be 'Reported')
  social_followers INTEGER,
  as_of_date       TEXT,
  source_url       TEXT NOT NULL,
  source_date      TEXT,
  label            TEXT NOT NULL CHECK (label IN ('Confirmed','Reported','Rumor','ESTIMATE')),
  note             TEXT,
  CHECK (salary_usd IS NULL OR label = 'Reported')
);

CREATE TABLE athlete_deals (
  id          TEXT PRIMARY KEY,
  athlete_id  TEXT NOT NULL REFERENCES athletes(id),
  brand       TEXT NOT NULL,
  industry    TEXT NOT NULL CHECK (industry IN ('healthcare','fashion','beauty','tech','finance',
                                                'food & beverage','auto','media & broadcasting','sporting goods','collectibles','retail','consumer goods','gaming & fantasy','professional services','sports leagues','travel','other')),
  deal_type   TEXT NOT NULL,
  value_usd   NUMERIC,            -- NULL when not disclosed; never filled in
  start_date  TEXT,
  as_of_date  TEXT,
  source_url  TEXT NOT NULL,
  source_date TEXT,
  label       TEXT NOT NULL CHECK (label IN ('Confirmed','Reported','Rumor','ESTIMATE')),
  note        TEXT
);

CREATE TABLE athlete_cited_values (
  id          TEXT PRIMARY KEY,
  athlete_id  TEXT NOT NULL REFERENCES athletes(id),
  outlet      TEXT NOT NULL,      -- who published the value
  metric      TEXT NOT NULL,      -- e.g. 'NIL valuation', 'endorsement earnings (annual)'
  value_usd   NUMERIC NOT NULL,
  as_of_date  TEXT,
  source_url  TEXT NOT NULL,
  source_date TEXT,
  label       TEXT NOT NULL CHECK (label IN ('Confirmed','Reported','Rumor','ESTIMATE')),
  note        TEXT
);

-- Inputs for the athlete value ESTIMATE range (the range itself is computed in rise/athlete_value.py).
-- Wikipedia pageviews are matched on fan_interest.entity = athletes.name.
CREATE VIEW athlete_value_inputs AS
SELECT
  a.id   AS athlete_id,
  a.name AS athlete,
  a.team_id,
  -- the figure on the athlete's own row; if that is blank, the latest published Instagram figure, then any platform
  COALESCE(a.social_followers,
           (SELECT f.value FROM fan_interest f WHERE f.entity = a.name AND f.metric = 'instagram_followers' ORDER BY f.date DESC LIMIT 1),
           (SELECT f.value FROM fan_interest f WHERE f.entity = a.name AND f.metric = 'total_followers' ORDER BY f.date DESC LIMIT 1),
           (SELECT MAX(f.value) FROM fan_interest f WHERE f.entity = a.name AND f.metric IN ('tiktok_followers', 'x_followers'))
  ) AS social_followers,
  (SELECT COUNT(*) FROM athlete_deals d WHERE d.athlete_id = a.id)                          AS deal_count,
  (SELECT COUNT(*) FROM athlete_deals d WHERE d.athlete_id = a.id AND d.value_usd IS NOT NULL) AS disclosed_deal_count,
  (SELECT SUM(d.value_usd) FROM athlete_deals d WHERE d.athlete_id = a.id)                   AS disclosed_deal_total_usd,
  (SELECT AVG(f.value) FROM fan_interest f
     WHERE f.entity = a.name AND f.metric = 'wikipedia_pageviews')                           AS avg_daily_pageviews,
  (SELECT COUNT(*) FROM fan_interest f
     WHERE f.entity = a.name AND f.metric = 'wikipedia_pageviews')                           AS pageview_days,
  -- Only off-court / endorsement earnings figures for the most recent period feed the estimate.
  -- Other cited figures (salary, total earnings, NIL valuations, older years) are shown but not used.
  (SELECT COUNT(*) FROM athlete_cited_values c WHERE c.athlete_id = a.id AND (lower(c.metric) LIKE '%off-court%' OR lower(c.metric) LIKE '%endorsement%') AND c.as_of_date = (SELECT MAX(c2.as_of_date) FROM athlete_cited_values c2 WHERE c2.athlete_id = a.id AND (lower(c2.metric) LIKE '%off-court%' OR lower(c2.metric) LIKE '%endorsement%'))) AS cited_value_count,
  (SELECT MIN(c.value_usd) FROM athlete_cited_values c WHERE c.athlete_id = a.id AND (lower(c.metric) LIKE '%off-court%' OR lower(c.metric) LIKE '%endorsement%') AND c.as_of_date = (SELECT MAX(c2.as_of_date) FROM athlete_cited_values c2 WHERE c2.athlete_id = a.id AND (lower(c2.metric) LIKE '%off-court%' OR lower(c2.metric) LIKE '%endorsement%'))) AS cited_value_min_usd,
  (SELECT MAX(c.value_usd) FROM athlete_cited_values c WHERE c.athlete_id = a.id AND (lower(c.metric) LIKE '%off-court%' OR lower(c.metric) LIKE '%endorsement%') AND c.as_of_date = (SELECT MAX(c2.as_of_date) FROM athlete_cited_values c2 WHERE c2.athlete_id = a.id AND (lower(c2.metric) LIKE '%off-court%' OR lower(c2.metric) LIKE '%endorsement%'))) AS cited_value_max_usd
FROM athletes a;

-- ---------------- Activation planner (public info only) ----------------

CREATE TABLE local_partners (
  id          TEXT PRIMARY KEY,
  name        TEXT NOT NULL,
  city        TEXT NOT NULL,
  type        TEXT NOT NULL CHECK (type IN ('nonprofit','venue','women-owned business','creator',
                                            'DJ/talent','media','community org')),
  focus_area  TEXT,
  industry    TEXT CHECK (industry IS NULL OR industry IN ('healthcare','fashion','beauty','tech','finance',
                                                           'food & beverage','auto','media & broadcasting','sporting goods','collectibles','retail','consumer goods','gaming & fantasy','professional services','sports leagues','travel','other')),
  contact_url TEXT,               -- public website only; never personal emails or phone numbers
  as_of_date  TEXT NOT NULL,
  source_url  TEXT NOT NULL,
  source_date TEXT,
  label       TEXT NOT NULL CHECK (label IN ('Confirmed','Reported','Rumor','ESTIMATE')),
  note        TEXT
);

CREATE TABLE athlete_city_ties (
  id          TEXT PRIMARY KEY,
  athlete_id  TEXT NOT NULL REFERENCES athletes(id),
  city        TEXT NOT NULL,
  tie_type    TEXT NOT NULL CHECK (tie_type IN ('hometown','college','current team','past team')),
  as_of_date  TEXT NOT NULL,
  source_url  TEXT NOT NULL,
  source_date TEXT,
  label       TEXT NOT NULL CHECK (label IN ('Confirmed','Reported','Rumor','ESTIMATE')),
  note        TEXT
);

CREATE TABLE events (
  id          TEXT PRIMARY KEY,
  name        TEXT NOT NULL,
  city        TEXT NOT NULL,
  date        TEXT NOT NULL,
  type        TEXT NOT NULL CHECK (type IN ('WNBA game','All-Star','festival','community event')),
  venue       TEXT,
  as_of_date  TEXT NOT NULL,
  source_url  TEXT NOT NULL,
  source_date TEXT,
  label       TEXT NOT NULL CHECK (label IN ('Confirmed','Reported','Rumor','ESTIMATE')),
  note        TEXT
);

CREATE TABLE expansion (
  id                TEXT PRIMARY KEY,
  city              TEXT NOT NULL,
  league            TEXT NOT NULL,
  status            TEXT NOT NULL CHECK (status IN ('rumored','bidding','awarded','launched','withdrawn')),
  team_id           TEXT REFERENCES teams(id),
  team_name         TEXT,
  ownership_group   TEXT,
  expansion_fee_usd NUMERIC,      -- NULL when not disclosed; never filled in
  announced_date    TEXT,
  target_season     INTEGER,
  arena             TEXT,
  as_of_date        TEXT NOT NULL,
  source_url        TEXT NOT NULL,
  source_date       TEXT,
  label             TEXT NOT NULL CHECK (label IN ('Confirmed','Reported','Rumor','ESTIMATE')),
  note              TEXT
);

CREATE TABLE news_items (
  id          TEXT PRIMARY KEY,
  date        TEXT NOT NULL,
  headline    TEXT NOT NULL,
  category    TEXT NOT NULL CHECK (category IN ('deal','ownership','expansion','valuation','media','athlete','other')),
  entity_type TEXT CHECK (entity_type IS NULL OR entity_type IN ('team','athlete','league','owner','city','brand','other')),
  entity      TEXT,
  summary     TEXT,               -- your own one-line summary; never pasted article text
  image_url   TEXT,               -- picture supplied by the feed, shown beside the headline
  tags        TEXT,               -- hand-entered tags, 'Group: tag; Group: tag' (blank = read from the headline)
  companies   TEXT,               -- hand-entered company names, separated by ;
  amount_usd  REAL,               -- dollar figure published in the item (never estimated)
  why_it_matters TEXT,            -- your own note on why investors should care
  as_of_date  TEXT,
  source_url  TEXT NOT NULL,
  source_date TEXT,
  label       TEXT NOT NULL CHECK (label IN ('Confirmed','Reported','Rumor','ESTIMATE')),
  note        TEXT
);

-- Public social voices a brand could follow or consider. Follower counts only when a published source states them.
CREATE TABLE influencers (
  id          TEXT PRIMARY KEY,
  name        TEXT NOT NULL,
  kind        TEXT NOT NULL CHECK (kind IN ('creator','podcast or show','media personality','media brand','athlete')),
  platform    TEXT NOT NULL CHECK (platform IN ('Instagram','TikTok','YouTube','X','Podcast','Multiple')),
  handle      TEXT,
  profile_url TEXT,
  followers   REAL,               -- blank unless a published source states it
  focus       TEXT,
  city        TEXT,
  as_of_date  TEXT NOT NULL,
  source_url  TEXT NOT NULL,
  source_date TEXT,
  label       TEXT NOT NULL CHECK (label IN ('Confirmed','Reported','Rumor','ESTIMATE')),
  note        TEXT
);

-- One row per published result of a marketing or social campaign. Value stays blank when no number was published.
CREATE TABLE campaign_results (
  id            TEXT PRIMARY KEY,
  campaign      TEXT NOT NULL,
  brand         TEXT NOT NULL,
  partner       TEXT,
  partner_type  TEXT CHECK (partner_type IS NULL OR partner_type IN ('league','team','athlete','event','other')),
  league        TEXT,
  sport         TEXT,
  start_date    TEXT,
  platforms     TEXT,
  what_they_did TEXT,
  metric        TEXT NOT NULL CHECK (metric IN ('impressions','views','engagements','reach','followers gained','sales',
                                                'earned media value','sign-ups','attendance','other')),
  value         REAL,
  unit          TEXT CHECK (unit IS NULL OR unit IN ('count','USD','percent')),
  result_text   TEXT,
  as_of_date    TEXT NOT NULL,
  source_url    TEXT NOT NULL,
  source_date   TEXT,
  label         TEXT NOT NULL CHECK (label IN ('Confirmed','Reported','Rumor','ESTIMATE')),
  note          TEXT
);

-- Facts about a team's home arena: size, other tenants, other events, crowds. One row per fact.
CREATE TABLE arena_facts (
  id          TEXT PRIMARY KEY,
  team_id     TEXT NOT NULL REFERENCES teams(id),
  arena_name  TEXT,
  fact        TEXT NOT NULL CHECK (fact IN ('capacity','year opened','operator','other tenant','other events',
                                            'average attendance','sellouts','venue change')),
  value       REAL,
  text        TEXT,
  season      TEXT,
  as_of_date  TEXT NOT NULL,
  source_url  TEXT NOT NULL,
  source_date TEXT,
  label       TEXT NOT NULL CHECK (label IN ('Confirmed','Reported','Rumor','ESTIMATE')),
  note        TEXT
);

-- Published TV audiences for broadcasts. Media-business data, not game statistics.
CREATE TABLE tv_audiences (
  id                TEXT PRIMARY KEY,
  event             TEXT NOT NULL,
  event_date        TEXT,
  network           TEXT,
  teams             TEXT,
  featured_athletes TEXT,
  avg_viewers       REAL NOT NULL,
  peak_viewers      REAL,
  as_of_date        TEXT NOT NULL,
  source_url        TEXT NOT NULL,
  source_date       TEXT,
  label             TEXT NOT NULL CHECK (label IN ('Confirmed','Reported','Rumor','ESTIMATE')),
  note              TEXT
);

-- What is working in women's sports marketing, each backed by a published figure or example.
CREATE TABLE trends (
  id            TEXT PRIMARY KEY,
  trend         TEXT NOT NULL,
  what_it_means TEXT,
  evidence      TEXT NOT NULL,
  how_to_use_it TEXT,
  category      TEXT CHECK (category IS NULL OR category IN ('content','athletes','live events','community','retail & product','media','measurement')),
  as_of_date    TEXT NOT NULL,
  source_url    TEXT NOT NULL,
  source_date   TEXT,
  label         TEXT NOT NULL CHECK (label IN ('Confirmed','Reported','Rumor','ESTIMATE')),
  note          TEXT
);
