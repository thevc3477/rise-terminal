-- RISE data model, version 2. One SQLite file (default ~/rise/data/rise.db).
-- Rule: every fact row points at one row in `sources`. Nothing is stored without a link and a date.
PRAGMA foreign_keys = ON;

-- Where a fact came from. One row per (link, estimate-or-not).
CREATE TABLE sources (
  id             INTEGER PRIMARY KEY,
  url            TEXT NOT NULL,
  publisher      TEXT NOT NULL,              -- the website or organisation
  published_date TEXT,                       -- when the source was published (YYYY-MM-DD), if known
  accessed_date  TEXT,                       -- when RISE recorded it
  source_type    TEXT NOT NULL CHECK (source_type IN
                   ('sec_filing','irs_filing','press_release','government','university','official_site',
                    'public_data_api','news','research_firm','encyclopedia','other')),
  tier           TEXT CHECK (tier IN ('Official','News','Research','Reference')),   -- shown beside every fact in the app
  in_scope       INTEGER NOT NULL CHECK (in_scope IN (0,1)),      -- 1 = an official kind of source
  is_estimate    INTEGER NOT NULL DEFAULT 0 CHECK (is_estimate IN (0,1)),
  UNIQUE (url, is_estimate)
);

CREATE TABLE leagues (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, sport TEXT, country TEXT,
  source_id INTEGER NOT NULL REFERENCES sources(id)
);

CREATE TABLE teams (
  id TEXT PRIMARY KEY, league_id TEXT NOT NULL REFERENCES leagues(id), name TEXT NOT NULL,
  city TEXT, market TEXT, start_year INTEGER, status TEXT, official_site TEXT,
  confidence TEXT NOT NULL, as_of_date TEXT, note TEXT,
  source_id INTEGER NOT NULL REFERENCES sources(id)
);

CREATE TABLE athletes (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, team_id TEXT REFERENCES teams(id), position TEXT,
  salary_usd REAL,                                    -- only when a source reports it
  confidence TEXT NOT NULL, as_of_date TEXT, note TEXT,
  source_id INTEGER NOT NULL REFERENCES sources(id)
);

-- Companies that sponsor. Built from the deals; the website is only used to show a logo.
CREATE TABLE brands (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, industry TEXT, website_domain TEXT
);

CREATE TABLE venues (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, team_id TEXT REFERENCES teams(id),
  naming_partner_brand_id INTEGER REFERENCES brands(id), naming_partner TEXT, owner_entity TEXT,
  confidence TEXT NOT NULL, as_of_date TEXT, note TEXT,
  source_id INTEGER NOT NULL REFERENCES sources(id)
);

-- Size, year opened, other tenants, crowds... one row per fact about a venue.
CREATE TABLE venue_facts (
  id TEXT PRIMARY KEY, venue_id TEXT NOT NULL REFERENCES venues(id), fact TEXT NOT NULL,
  value REAL, text TEXT, season TEXT, confidence TEXT NOT NULL, as_of_date TEXT, note TEXT,
  source_id INTEGER NOT NULL REFERENCES sources(id)
);

CREATE TABLE owners (
  id TEXT PRIMARY KEY, team_id TEXT NOT NULL REFERENCES teams(id), name TEXT NOT NULL, role TEXT,
  stake_note TEXT, other_holdings TEXT, confidence TEXT NOT NULL, as_of_date TEXT, note TEXT,
  source_id INTEGER NOT NULL REFERENCES sources(id)
);

-- Every sponsorship in one table: league, team and athlete deals. Exactly one of the three "with" columns is set.
CREATE TABLE deals (
  id TEXT PRIMARY KEY,
  brand_id   INTEGER NOT NULL REFERENCES brands(id),
  party_type TEXT NOT NULL CHECK (party_type IN ('league','team','athlete')),
  league_id  TEXT REFERENCES leagues(id),
  team_id    TEXT REFERENCES teams(id),
  athlete_id TEXT REFERENCES athletes(id),
  industry TEXT, category TEXT, deal_type TEXT,
  value_usd REAL,                                     -- blank unless a price was published
  start_date TEXT, term TEXT,
  confidence TEXT NOT NULL, as_of_date TEXT, note TEXT,
  source_id INTEGER NOT NULL REFERENCES sources(id),
  CHECK ((party_type = 'league' AND league_id IS NOT NULL) OR (party_type = 'team' AND team_id IS NOT NULL)
         OR (party_type = 'athlete' AND athlete_id IS NOT NULL))
);

CREATE TABLE transactions (id TEXT PRIMARY KEY, team_id TEXT REFERENCES teams(id), date TEXT, deal_type TEXT, buyer TEXT, seller TEXT,
  stake_pct REAL, price_usd REAL, implied_valuation_usd REAL, valuation_basis TEXT, co_investors TEXT, control TEXT, status TEXT, scope TEXT,
  confidence TEXT NOT NULL, as_of_date TEXT, note TEXT, source_id INTEGER NOT NULL REFERENCES sources(id));
CREATE TABLE event_bids (id TEXT PRIMARY KEY, event TEXT, event_year INTEGER, who TEXT, who_type TEXT, place TEXT, what TEXT,
  amount_usd REAL, amount_text TEXT, status TEXT, confidence TEXT NOT NULL, as_of_date TEXT, note TEXT,
  source_id INTEGER NOT NULL REFERENCES sources(id));
CREATE TABLE team_revenue (id TEXT PRIMARY KEY, team_id TEXT REFERENCES teams(id), outlet TEXT, year INTEGER, revenue_usd REAL,
  operating_income_usd REAL, confidence TEXT NOT NULL, as_of_date TEXT, note TEXT, source_id INTEGER NOT NULL REFERENCES sources(id));
CREATE TABLE valuations (
  id TEXT PRIMARY KEY, team_id TEXT NOT NULL REFERENCES teams(id), outlet TEXT NOT NULL, year INTEGER NOT NULL,
  value_usd REAL, confidence TEXT NOT NULL, as_of_date TEXT, note TEXT,
  source_id INTEGER NOT NULL REFERENCES sources(id)
);

-- Numbers that change over time. Totals only: no row ever describes an individual fan.
CREATE TABLE metrics (
  id TEXT PRIMARY KEY,
  entity_type TEXT NOT NULL CHECK (entity_type IN ('team','athlete','league')),
  entity_id   TEXT NOT NULL,
  metric TEXT NOT NULL, date TEXT NOT NULL, value REAL,
  confidence TEXT NOT NULL, note TEXT,
  source_id INTEGER NOT NULL REFERENCES sources(id)
);
CREATE INDEX metrics_lookup ON metrics (entity_type, entity_id, metric, date);

-- Supporting tables, carried over as they are, each row linked to its source.
CREATE TABLE athlete_city_ties (id TEXT PRIMARY KEY, athlete_id TEXT NOT NULL REFERENCES athletes(id), city TEXT, tie_type TEXT,
  confidence TEXT NOT NULL, as_of_date TEXT, note TEXT, source_id INTEGER NOT NULL REFERENCES sources(id));
CREATE TABLE athlete_cited_values (id TEXT PRIMARY KEY, athlete_id TEXT NOT NULL REFERENCES athletes(id), outlet TEXT, metric TEXT, value_usd REAL,
  confidence TEXT NOT NULL, as_of_date TEXT, note TEXT, source_id INTEGER NOT NULL REFERENCES sources(id));
CREATE TABLE expansion (id TEXT PRIMARY KEY, city TEXT, league_id TEXT REFERENCES leagues(id), status TEXT, team_id TEXT, team_name TEXT,
  ownership_group TEXT, expansion_fee_usd REAL, announced_date TEXT, target_season INTEGER, arena TEXT,
  confidence TEXT NOT NULL, as_of_date TEXT, note TEXT, source_id INTEGER NOT NULL REFERENCES sources(id));
CREATE TABLE events (id TEXT PRIMARY KEY, name TEXT, city TEXT, date TEXT, type TEXT, venue TEXT,
  confidence TEXT NOT NULL, as_of_date TEXT, note TEXT, source_id INTEGER NOT NULL REFERENCES sources(id));
CREATE TABLE local_partners (id TEXT PRIMARY KEY, name TEXT, city TEXT, type TEXT, focus_area TEXT, industry TEXT, website TEXT,
  confidence TEXT NOT NULL, as_of_date TEXT, note TEXT, source_id INTEGER NOT NULL REFERENCES sources(id));
-- Game calendar only: dates and opponents. No scores or statistics are stored anywhere in RISE.
CREATE TABLE games (id TEXT PRIMARY KEY, team_id TEXT REFERENCES teams(id), date TEXT, home_away TEXT, opponent TEXT, phase TEXT,
  venue TEXT, attendance REAL,    -- announced crowd: business data. Scores and statistics are never stored.
  confidence TEXT NOT NULL, as_of_date TEXT, note TEXT, source_id INTEGER NOT NULL REFERENCES sources(id));
CREATE TABLE news_items (id TEXT PRIMARY KEY, date TEXT, headline TEXT, category TEXT, entity_type TEXT, entity TEXT, image_url TEXT,
  why_it_matters TEXT,            -- one line for investors
  why_is_automatic INTEGER,       -- 1 = written by rule from the tags, 0 = written by hand
  is_business INTEGER,
  confidence TEXT NOT NULL, note TEXT, source_id INTEGER NOT NULL REFERENCES sources(id));
-- The news tape. Each row below hangs off one news item, and so off that item's source.
CREATE TABLE news_tags (news_id TEXT NOT NULL REFERENCES news_items(id), tag_group TEXT NOT NULL, tag TEXT NOT NULL,
  PRIMARY KEY (news_id, tag_group, tag));
CREATE TABLE news_entities (news_id TEXT NOT NULL REFERENCES news_items(id),
  kind TEXT NOT NULL CHECK (kind IN ('team','athlete','brand','league')), name TEXT NOT NULL,
  team_id TEXT REFERENCES teams(id), athlete_id TEXT REFERENCES athletes(id), brand_id INTEGER REFERENCES brands(id),
  PRIMARY KEY (news_id, kind, name));
CREATE TABLE news_amounts (news_id TEXT NOT NULL REFERENCES news_items(id), amount_usd REAL NOT NULL,
  taken_from TEXT NOT NULL CHECK (taken_from IN ('headline','entered by hand')),
  source_id INTEGER NOT NULL REFERENCES sources(id));   -- the figure's source is the news item's own link
CREATE TABLE news_deal_links (news_id TEXT NOT NULL REFERENCES news_items(id), deal_id TEXT NOT NULL REFERENCES deals(id),
  PRIMARY KEY (news_id, deal_id));
CREATE INDEX news_date ON news_items(date);
CREATE INDEX news_tag ON news_tags(tag_group, tag);
CREATE TABLE campaign_results (id TEXT PRIMARY KEY, campaign TEXT, brand TEXT, partner TEXT, partner_type TEXT, league TEXT, sport TEXT,
  start_date TEXT, platforms TEXT, what_they_did TEXT, metric TEXT, value REAL, unit TEXT, result_text TEXT,
  confidence TEXT NOT NULL, as_of_date TEXT, note TEXT, source_id INTEGER NOT NULL REFERENCES sources(id));
CREATE TABLE tv_audiences (id TEXT PRIMARY KEY, event TEXT, event_date TEXT, network TEXT, teams TEXT, featured_athletes TEXT,
  avg_viewers REAL, peak_viewers REAL, confidence TEXT NOT NULL, as_of_date TEXT, note TEXT,
  source_id INTEGER NOT NULL REFERENCES sources(id));
CREATE TABLE influencers (id TEXT PRIMARY KEY, name TEXT, kind TEXT, platform TEXT, handle TEXT, profile_url TEXT, followers REAL, focus TEXT, city TEXT,
  confidence TEXT NOT NULL, as_of_date TEXT, note TEXT, source_id INTEGER NOT NULL REFERENCES sources(id));
CREATE TABLE trends (id TEXT PRIMARY KEY, trend TEXT, what_it_means TEXT, evidence TEXT, how_to_use_it TEXT, category TEXT,
  confidence TEXT NOT NULL, as_of_date TEXT, note TEXT, source_id INTEGER NOT NULL REFERENCES sources(id));

-- A record of every refresh and every model run.
CREATE TABLE refresh_log (
  id INTEGER PRIMARY KEY, job TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT,
  ok INTEGER, rows_added INTEGER DEFAULT 0, rows_changed INTEGER DEFAULT 0, message TEXT
);
