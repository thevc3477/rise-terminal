"""Find sponsors: brands worth approaching for a team or an athlete, built only from rows already in RISE.

Nothing is invented. Every suggestion is a brand that already has a deal on record somewhere in the data,
with the indicators behind it and the sources. It cannot see exclusivity clauses or budgets.

Every brand gets a score out of 12. Each point comes from one indicator, and the page shows all of them:

  open category        3  you have no partner on record in the brand's industry
  works with your side 2  team: it already sponsors one of your athletes / athlete: it already sponsors your team
  reach                0-3  different teams, athletes and leagues it works with (2+ = 1, 4+ = 2, 7+ = 3)
  backs the league     1  it has a league-level deal
  published spend      1  at least one of its deals has a published price
  recent deal          1  a deal that started in the last 18 months
  in the news          1  named in a headline in the last 180 days
"""

from __future__ import annotations

import re
from datetime import date

import pandas as pd

MAX_SCORE = 12
INDICATORS = [
    ("open_pts", "Open category", 3, "You have no partner on record in the brand's industry."),
    ("yours_pts", "Works with your side", 2, "For a team: it already sponsors one of your athletes. For an athlete: it already sponsors your team."),
    ("reach_pts", "Reach", 3, "How many different teams, athletes and leagues it works with: 2 or more = 1 point, 4 or more = 2, 7 or more = 3."),
    ("league_pts", "Backs the league", 1, "It has a league-level deal."),
    ("spend_pts", "Published spend", 1, "At least one of its deals has a published price."),
    ("recent_pts", "Recent deal", 1, "A deal that started in the last 18 months."),
    ("news_pts", "In the news", 1, "Named in a headline in the last 180 days."),
]
COLUMNS = ["brand", "industry", "score", "open_category", "reach", "activity", "works_with", "your_people",
           "backs_league", "backs_teams", "backs_athletes", "disclosed_usd", "priced_deals", "latest_start",
           "news_mentions", "deal_types", "confirmed_share", "sources"] + [k for k, *_ in INDICATORS]


def _all_deals(deals: pd.DataFrame, athlete_deals: pd.DataFrame, teams: pd.DataFrame, athletes: pd.DataFrame) -> pd.DataFrame:
    """One row per deal: brand, industry, who it is with, and that property's key."""
    rows = []
    tname = teams.set_index("id")["name"] if not teams.empty else {}
    aname = athletes.set_index("id")["name"] if not athletes.empty else {}
    for _, d in deals.iterrows():
        if isinstance(d.get("team_id"), str) and d["team_id"]:
            key, who, kind = f"team:{d['team_id']}", tname.get(d["team_id"], d["team_id"]), "team"
        else:
            key, who, kind = f"league:{d.get('league')}", f"{d.get('league')} (league)", "league"
        rows.append({"brand": d["partner"], "industry": d["industry"], "with": who, "with_key": key, "with_kind": kind,
                     "deal_type": d["deal_type"], "value_usd": d.get("value_usd"), "start_date": d.get("start_date"),
                     "source_url": d["source_url"], "label": d["label"]})
    for _, d in athlete_deals.iterrows():
        rows.append({"brand": d["brand"], "industry": d["industry"], "with": aname.get(d["athlete_id"], d["athlete_id"]),
                     "with_key": f"athlete:{d['athlete_id']}", "with_kind": "athlete", "deal_type": d["deal_type"],
                     "value_usd": d.get("value_usd"), "start_date": d.get("start_date"),
                     "source_url": d["source_url"], "label": d["label"]})
    return pd.DataFrame(rows, columns=["brand", "industry", "with", "with_key", "with_kind", "deal_type", "value_usd",
                                       "start_date", "source_url", "label"])


def _news_counts(brands, news: pd.DataFrame | None, today: date, days: int = 180) -> dict:
    if news is None or news.empty:
        return {b: 0 for b in brands}
    when = pd.to_datetime(news["date"], errors="coerce")
    heads = news[when >= pd.Timestamp(today) - pd.Timedelta(days=days)]["headline"].astype(str)
    out = {}
    for b in brands:
        pat = re.compile(r"(?<![A-Za-z0-9])" + re.escape(str(b)) + r"(?![A-Za-z0-9])", re.IGNORECASE)
        out[b] = int(heads.map(lambda h: bool(pat.search(h))).sum())
    return out


def find_sponsors(kind: str, entity_id: str, deals: pd.DataFrame, athlete_deals: pd.DataFrame, teams: pd.DataFrame,
                  athletes: pd.DataFrame, industry: str | None = None, news: pd.DataFrame | None = None,
                  today: date | None = None) -> dict:
    """kind is 'team' or 'athlete'. Returns current partners, scored prospects, and open / taken industries."""
    today = today or date.today()
    allv = _all_deals(deals, athlete_deals, teams, athletes)
    me = f"{kind}:{entity_id}"
    mine = allv[allv["with_key"] == me]
    my_brands = {str(b).strip().lower() for b in mine["brand"]}
    taken = sorted(set(mine["industry"].dropna()))

    # "your side": a team's athletes, or an athlete's team
    if kind == "team":
        side = {f"athlete:{a}" for a in athletes[athletes["team_id"] == entity_id]["id"]} if not athletes.empty else set()
    else:
        t = athletes[athletes["id"] == entity_id]["team_id"] if not athletes.empty else pd.Series(dtype=str)
        side = {f"team:{t.iloc[0]}"} if len(t) and isinstance(t.iloc[0], str) else set()

    others = allv[(allv["with_key"] != me) & ~allv["brand"].astype(str).str.strip().str.lower().isin(my_brands)]
    if industry:
        others = others[others["industry"] == industry]
    news_n = _news_counts(others["brand"].unique(), news, today)
    recent_cut = pd.Timestamp(today) - pd.Timedelta(days=548)

    out = []
    for brand, g in others.groupby("brand"):
        ind = g["industry"].mode().iloc[0] if g["industry"].notna().any() else None
        partners = list(dict.fromkeys(g["with"]))
        kinds = set(g["with_kind"])
        reach = g["with_key"].nunique()
        yours = list(dict.fromkeys(g[g["with_key"].isin(side)]["with"]))
        priced = g["value_usd"].dropna()
        starts = pd.to_datetime(g["start_date"], errors="coerce").dropna()
        row = {
            "brand": brand, "industry": ind, "open_category": ind not in taken, "reach": reach, "activity": len(g),
            "works_with": ", ".join(partners[:4]) + (f" and {len(partners) - 4} more" if len(partners) > 4 else ""),
            "your_people": ", ".join(yours),
            "backs_league": "league" in kinds, "backs_teams": "team" in kinds, "backs_athletes": "athlete" in kinds,
            "disclosed_usd": float(priced.sum()) if len(priced) else None, "priced_deals": int(len(priced)),
            "latest_start": starts.max().date().isoformat() if len(starts) else None,
            "news_mentions": news_n.get(brand, 0),
            "deal_types": ", ".join(sorted(set(g["deal_type"].dropna().astype(str)))),
            "confirmed_share": float((g["label"] == "Confirmed").mean()),
            "sources": list(dict.fromkeys(g["source_url"]))[:3],
            "open_pts": 3 if ind not in taken else 0,
            "yours_pts": 2 if yours else 0,
            "reach_pts": 3 if reach >= 7 else 2 if reach >= 4 else 1 if reach >= 2 else 0,
            "league_pts": 1 if "league" in kinds else 0,
            "spend_pts": 1 if len(priced) else 0,
            "recent_pts": 1 if len(starts) and starts.max() >= recent_cut else 0,
            "news_pts": 1 if news_n.get(brand, 0) else 0,
        }
        row["score"] = sum(row[k] for k, *_ in INDICATORS)
        out.append(row)
    pros = pd.DataFrame(out, columns=COLUMNS)
    if not pros.empty:
        pros = pros.sort_values(["score", "reach", "activity", "brand"], ascending=[False, False, False, True]).reset_index(drop=True)
    all_ind = sorted(set(allv["industry"].dropna()))
    return {"current": mine.reset_index(drop=True), "prospects": pros,
            "taken_industries": taken, "open_industries": [i for i in all_ind if i not in taken]}


def reason(row) -> str:
    """Plain-language reason for one prospect row."""
    bits = []
    if row["open_category"]:
        bits.append(f"no {row['industry']} partner on record for you, so the category looks open")
    else:
        bits.append(f"you already have a {row['industry']} partner, so check exclusivity first")
    if row.get("your_people"):
        bits.append(f"already works with {row['your_people']}")
    kinds = [k for k, f in (("the league", row["backs_league"]), ("teams", row["backs_teams"]), ("athletes", row["backs_athletes"])) if f]
    bits.append(f"spends in women's basketball with {' and '.join(kinds)} ({row['activity']} deal(s) on record: {row['works_with']})")
    return "; ".join(bits)
