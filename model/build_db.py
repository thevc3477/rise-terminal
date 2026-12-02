"""Build the RISE database (schema v2) from the CSV files.

    python3 model/build_db.py                       # writes ~/rise/data/rise.db
    python3 model/build_db.py --db /some/where.db   # or anywhere else

It builds into a temporary file and swaps it in only if every row loaded, so a failed run never leaves a
half-built database. A row with no source link is refused, never guessed.
"""

from __future__ import annotations

import argparse
import csv
import os
import sqlite3
import sys
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SCHEMA = Path(__file__).resolve().parent / "schema_v2.sql"
DEFAULT_DB = Path(os.environ.get("RISE_DB", Path.home() / "rise" / "data" / "rise.db"))

sys.path.insert(0, str(ROOT))
from rise.tables import LABELS                                         # noqa: E402  (the one list of accepted labels)
from rise.sources import OFFICIAL_TYPES as IN_SCOPE, TIER, classify      # noqa: E402  (one shared definition of source kinds)


def rows(name: str) -> list[dict]:
    p = DATA / f"{name}.csv"
    if not p.exists():
        return []
    with p.open(newline="", encoding="utf-8-sig") as f:
        return [{k: (v.strip() if isinstance(v, str) else v) for k, v in r.items()} for r in csv.DictReader(f)]


def num(v):
    try:
        return float(str(v).replace(",", "").replace("$", "")) if v not in (None, "") else None
    except ValueError:
        return None


def build(db_path: Path) -> dict:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = db_path.with_suffix(".building")
    if tmp.exists():
        tmp.unlink()
    con = sqlite3.connect(tmp)
    con.executescript(SCHEMA.read_text())
    today = date.today().isoformat()
    refused: list[str] = []
    src_ids: dict[tuple, int] = {}
    known_pub = {r["url"]: r for r in rows("sources")}

    def source(r: dict, table: str):
        """Find or create the source row for a fact. Returns None (and records why) when the fact has no link."""
        url, label = r.get("source_url") or "", r.get("label") or ""
        if not url.startswith("http") or label not in LABELS:
            refused.append(f"{table} {r.get('id')}: no source link or label")
            return None
        est = 1 if label == "ESTIMATE" else 0
        key = (url, est)
        if key not in src_ids:
            kind = classify(url)
            pub = (known_pub.get(url, {}).get("publisher") or urlparse(url).netloc.replace("www.", ""))
            cur = con.execute("INSERT INTO sources (url, publisher, published_date, accessed_date, source_type, in_scope, is_estimate) "
                              "VALUES (?,?,?,?,?,?,?)", (url, pub, r.get("source_date") or None, r.get("as_of_date") or today, kind,
                                                         1 if kind in IN_SCOPE else 0, est))
            con.execute("UPDATE sources SET tier = ? WHERE id = ?", (TIER.get(kind, "News"), cur.lastrowid))
            src_ids[key] = cur.lastrowid
        return src_ids[key]

    def put(table: str, cols: list[str], values: list) -> None:
        con.execute(f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", values)

    # ---- leagues and teams
    team_rows = rows("teams")
    league_first = {}
    for r in team_rows:
        league_first.setdefault(r["league"], r)
    for lg, r in league_first.items():
        sid = source(r, "leagues")
        if sid:
            put("leagues", ["id", "name", "sport", "country", "source_id"], [lg, lg, "basketball" if lg == "WNBA" else None, None, sid])
    from rise.markets import market       # the same city names the app uses
    for r in team_rows:
        sid = source(r, "teams")
        if sid:
            put("teams", ["id", "league_id", "name", "city", "market", "start_year", "status", "official_site", "confidence", "as_of_date", "note", "source_id"],
                [r["id"], r["league"], r["name"], r["city"], market(r["city"], team=True), num(r["start_year"]), r["status"], r["official_site"] or None,
                 r["label"], r["as_of_date"] or None, r["note"] or None, sid])
    team_ids = {r["id"] for r in team_rows}
    team_by_name = {r["name"]: r["id"] for r in team_rows}

    # ---- athletes (follower counts go to metrics, below)
    ath_rows = rows("athletes")
    for r in ath_rows:
        sid = source(r, "athletes")
        if sid:
            put("athletes", ["id", "name", "team_id", "position", "salary_usd", "confidence", "as_of_date", "note", "source_id"],
                [r["id"], r["name"], r["team_id"] if r["team_id"] in team_ids else None, r["position"] or None, num(r["salary_usd"]),
                 r["label"], r["as_of_date"] or None, r["note"] or None, sid])
    ath_ids = {r["id"] for r in ath_rows}
    ath_by_name = {r["name"]: r["id"] for r in ath_rows}

    # ---- brands, from every deal
    domains = {r["brand"]: r["domain"] for r in rows("brand_domains")}
    brand_ids: dict[str, int] = {}

    def brand(name: str, industry: str):
        if name not in brand_ids:
            brand_ids[name] = con.execute("INSERT INTO brands (name, industry, website_domain) VALUES (?,?,?)",
                                          (name, industry or None, domains.get(name))).lastrowid
        return brand_ids[name]

    # ---- deals: team and league deals, then athlete deals, in one table
    deal_cols = ["id", "brand_id", "party_type", "league_id", "team_id", "athlete_id", "industry", "category", "deal_type", "value_usd",
                 "start_date", "term", "confidence", "as_of_date", "note", "source_id"]
    for r in rows("deals"):
        sid = source(r, "deals")
        if not sid:
            continue
        is_team = r["team_id"] in team_ids
        put("deals", deal_cols, [r["id"], brand(r["partner"], r["industry"]), "team" if is_team else "league",
                                 None if is_team else (r["league"] or "WNBA"), r["team_id"] if is_team else None, None,
                                 r["industry"], r["category"] or None, r["deal_type"], num(r["value_usd"]), r["start_date"] or None,
                                 r["term"] or None, r["label"], r["as_of_date"] or None, r["note"] or None, sid])
    for r in rows("athlete_deals"):
        sid = source(r, "athlete_deals")
        if not sid or r["athlete_id"] not in ath_ids:
            continue
        put("deals", deal_cols, [r["id"], brand(r["brand"], r["industry"]), "athlete", None, None, r["athlete_id"], r["industry"], None,
                                 r["deal_type"], num(r["value_usd"]), r["start_date"] or None, None, r["label"], r["as_of_date"] or None,
                                 r["note"] or None, sid])

    # ---- venues and their facts
    venue_of_team = {}
    for r in rows("arenas"):
        sid = source(r, "venues")
        if sid:
            partner = r["naming_rights_partner"] or None
            put("venues", ["id", "name", "team_id", "naming_partner_brand_id", "naming_partner", "owner_entity", "confidence", "as_of_date", "note", "source_id"],
                [r["id"], r["arena_name"], r["team_id"], brand_ids.get(partner), partner, r["owner_entity"] or None, r["label"],
                 r["as_of_date"] or None, r["note"] or None, sid])
            venue_of_team[r["team_id"]] = r["id"]
    for r in rows("arena_facts"):
        sid = source(r, "venue_facts")
        if sid and r["team_id"] in venue_of_team:
            put("venue_facts", ["id", "venue_id", "fact", "value", "text", "season", "confidence", "as_of_date", "note", "source_id"],
                [r["id"], venue_of_team[r["team_id"]], r["fact"], num(r["value"]), r["text"] or None, r["season"] or None, r["label"],
                 r["as_of_date"] or None, r["note"] or None, sid])

    # ---- owners, valuations
    for r in rows("owners"):
        sid = source(r, "owners")
        if sid:
            put("owners", ["id", "team_id", "name", "role", "stake_note", "other_holdings", "confidence", "as_of_date", "note", "source_id"],
                [r["id"], r["team_id"], r["owner_or_group"], r["role"] or None, r["stake_note"] or None, r["other_holdings"] or None,
                 r["label"], r["as_of_date"] or None, r["note"] or None, sid])
    for r in rows("valuations"):
        sid = source(r, "valuations")
        if sid:
            put("valuations", ["id", "team_id", "outlet", "year", "value_usd", "confidence", "as_of_date", "note", "source_id"],
                [r["id"], r["team_id"], r["outlet"], int(float(r["year"])), num(r["value_usd"]), r["label"], r["as_of_date"] or None,
                 r["note"] or None, sid])

    # ---- metrics: fan interest and follower counts (totals only)
    mcols = ["id", "entity_type", "entity_id", "metric", "date", "value", "confidence", "note", "source_id"]
    for r in rows("fan_interest"):
        ent = r["entity"]
        kind, eid = ("team", team_by_name[ent]) if ent in team_by_name else ("athlete", ath_by_name[ent]) if ent in ath_by_name else (None, None)
        sid = source(r, "metrics") if kind else None
        if sid:
            put("metrics", mcols, [r["id"], kind, eid, r["metric"], r["date"], num(r["value"]), r["label"], r["note"] or None, sid])
    for r in ath_rows:
        if num(r["social_followers"]) is not None and r["id"] in ath_ids:
            sid = source(r, "metrics")
            if sid:
                put("metrics", mcols, [f"M-FOL-{r['id']}", "athlete", r["id"], "social_followers_as_cited", r["as_of_date"] or today,
                                       num(r["social_followers"]), r["label"], "Follower figure cited on the athlete's own row.", sid])

    # ---- supporting tables, carried over
    simple = {
        "athlete_city_ties": (["id", "athlete_id", "city", "tie_type"], {}),
        "athlete_cited_values": (["id", "athlete_id", "outlet", "metric", "value_usd"], {}),
        "expansion": (["id", "city", "league", "status", "team_id", "team_name", "ownership_group", "expansion_fee_usd", "announced_date",
                       "target_season", "arena"], {"league": "league_id"}),
        "events": (["id", "name", "city", "date", "type", "venue"], {}),
        "local_partners": (["id", "name", "city", "type", "focus_area", "industry", "contact_url"], {"contact_url": "website"}),
        "campaign_results": (["id", "campaign", "brand", "partner", "partner_type", "league", "sport", "start_date", "platforms",
                              "what_they_did", "metric", "value", "unit", "result_text"], {}),
        "tv_audiences": (["id", "event", "event_date", "network", "teams", "featured_athletes", "avg_viewers", "peak_viewers"], {}),
        "influencers": (["id", "name", "kind", "platform", "handle", "profile_url", "followers", "focus", "city"], {}),
        "trends": (["id", "trend", "what_it_means", "evidence", "how_to_use_it", "category"], {}),
    }
    for extra, cols in (("transactions", ["id", "team_id", "date", "deal_type", "buyer", "seller", "stake_pct", "price_usd", "implied_valuation_usd",
                                          "valuation_basis", "co_investors", "control", "status", "scope"]),
                        ("event_bids", ["id", "event", "event_year", "who", "who_type", "place", "what", "amount_usd", "amount_text", "status"]),
                        ("team_revenue", ["id", "team_id", "outlet", "year", "revenue_usd", "operating_income_usd"])):
        if (ROOT / "data" / f"{extra}.csv").exists():
            simple[extra] = (cols, {})
    numeric = {"amount_usd", "event_year", "stake_pct", "price_usd", "implied_valuation_usd", "revenue_usd", "operating_income_usd", "year", "value_usd", "expansion_fee_usd", "target_season", "value", "avg_viewers", "peak_viewers", "followers"}
    for table, (cols, rename) in simple.items():
        for r in rows(table):
            if table in ("athlete_city_ties", "athlete_cited_values") and r["athlete_id"] not in ath_ids:
                continue
            sid = source(r, table)
            if sid:
                put(table, [rename.get(c, c) for c in cols] + ["confidence", "as_of_date", "note", "source_id"],
                    [(num(r.get(c)) if c in numeric else (r.get(c) or None)) for c in cols] + [r["label"], r.get("as_of_date") or None, r.get("note") or None, sid])
    if (ROOT / "data" / "games.csv").exists():
        for r in rows("games"):
            sid = source(r, "games")
            if sid:
                put("games", ["id", "team_id", "date", "home_away", "opponent", "phase", "venue", "attendance", "confidence", "as_of_date", "note", "source_id"],
                    [r["id"], r["team_id"], r["date"], r["home_away"], r["opponent"], r["phase"], r.get("venue") or None, num(r.get("attendance")),
                     r["label"], r["as_of_date"], r["note"], sid])

    # ---- the news tape: tags, who is named, dollar figures and related deals, all read from the headline
    import pandas as pd
    from rise.newsintel import Names, enrich
    frame = lambda n: pd.DataFrame(rows(n))                                   # noqa: E731
    names = Names(frame("teams"), frame("athletes"), frame("deals"), frame("athlete_deals"),
                  [r["brand"] for r in rows("brand_domains")] if (ROOT / "data" / "brand_domains.csv").exists() else [])
    news_rows = rows("news_items")
    tape = enrich(pd.DataFrame(news_rows), names, frame("deals"), frame("athlete_deals")) if news_rows else pd.DataFrame()
    deal_ids_ok = {x[0] for x in con.execute("SELECT id FROM deals")}
    for r, (_, t) in zip(news_rows, tape.iterrows()):
        sid = source(r, "news_items")
        if not sid:
            continue
        put("news_items", ["id", "date", "headline", "category", "entity_type", "entity", "image_url", "why_it_matters", "why_is_automatic",
                           "is_business", "confidence", "note", "source_id"],
            [r["id"], r["date"], r["headline"], r["category"], r.get("entity_type") or None, r.get("entity") or None, r.get("image_url") or None,
             t["why"] or None, int(bool(t["why_auto"])), int(bool(t["business"])), r["label"], r.get("note") or None, sid])
        for tg in t["tags"]:
            g, name = tg.split(": ", 1)
            put("news_tags", ["news_id", "tag_group", "tag"], [r["id"], g, name])
        for name in t["teams"]:
            put("news_entities", ["news_id", "kind", "name", "team_id"], [r["id"], "team", name, names.team_id.get(name)])
        for name in t["athletes"]:
            put("news_entities", ["news_id", "kind", "name", "athlete_id"], [r["id"], "athlete", name, names.athlete_id.get(name) if names.athlete_id.get(name) in ath_ids else None])
        for name in t["brands"]:
            put("news_entities", ["news_id", "kind", "name", "brand_id"], [r["id"], "brand", name, brand_ids.get(names.brand_full.get(name, name))])
        for name in t["leagues"]:
            put("news_entities", ["news_id", "kind", "name"], [r["id"], "league", name])
        if t["amount"] == t["amount"] and t["amount"]:
            put("news_amounts", ["news_id", "amount_usd", "taken_from", "source_id"], [r["id"], float(t["amount"]), t["amount_from"], sid])
        for did in t["deal_ids"]:
            if did in deal_ids_ok:
                put("news_deal_links", ["news_id", "deal_id"], [r["id"], did])

    con.execute("INSERT INTO refresh_log (job, started_at, finished_at, ok, message) VALUES ('build_db', datetime('now'), datetime('now'), 1, ?)",
                (f"built from CSVs; {len(refused)} row(s) refused",))
    con.commit()
    problems = con.execute("PRAGMA foreign_key_check").fetchall()
    tables = [t for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    counts = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}
    by_type = con.execute("SELECT source_type, in_scope, COUNT(*) FROM sources GROUP BY 1,2 ORDER BY 3 DESC").fetchall()
    con.close()
    if problems:
        tmp.unlink()
        raise SystemExit(f"Not saved: {len(problems)} row(s) point at something that does not exist: {problems[:5]}")
    os.replace(tmp, db_path)
    return {"counts": counts, "refused": refused, "by_type": by_type}


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=Path, default=DEFAULT_DB)
    args = ap.parse_args()
    out = build(args.db)
    print(f"Database written to {args.db}\n")
    for t, n in out["counts"].items():
        print(f"  {t:<22}{n:>7,}")
    print("\nSources by kind (in scope = an allowed kind for refreshes):")
    for kind, scope, n in out["by_type"]:
        print(f"  {kind:<18}{'in scope' if scope else 'outside':<10}{n:>5}")
    print(f"\nRows refused (no source link or label): {len(out['refused'])}")
    for r in out["refused"][:10]:
        print("  ", r)
