"""The trust page's numbers: how solid RISE's facts are, where they come from, and how recently each was checked.

Everything is counted from the data itself, so the page cannot claim more than the tables hold.
"""

from __future__ import annotations

from datetime import date
from urllib.parse import urlparse

import pandas as pd

from .sources import tier
from .tables import LABELS

# Collected automatically in bulk (one row per day, headline or game). Shown separately so they do not swamp the
# researched facts: 10,000 daily page-view counts would otherwise make everything look "Confirmed".
BULK = ("fan_interest", "news_items", "games")
PLAIN = {"teams": "Teams", "owners": "Owners", "transactions": "Ownership deals", "valuations": "Valuations", "team_revenue": "Revenue figures",
         "deals": "Team and league deals", "athlete_deals": "Athlete deals", "athletes": "Athletes", "arenas": "Arenas", "arena_facts": "Arena facts",
         "expansion": "Expansion", "tv_audiences": "TV audiences", "campaign_results": "Campaign results", "influencers": "Influencers",
         "events": "Events", "local_partners": "Local partners", "trends": "Trends", "athlete_cited_values": "Athlete values (published)",
         "athlete_city_ties": "Athlete city ties", "fan_interest": "Fan interest (daily counts)", "news_items": "News headlines",
         "games": "Game calendar and attendance", "event_bids": "Event and venue spending"}


def facts(tables: dict, games: pd.DataFrame = None) -> pd.DataFrame:
    """One row per fact in RISE: which table, its label, source link, source tier and the date it was last checked."""
    parts = []
    src = dict(tables)
    if games is not None and not games.empty:
        src["games"] = games
    for name, df in src.items():
        if df is None or df.empty or "label" not in df or "source_url" not in df or name == "sources":
            continue
        d = df[["label", "source_url"]].copy()
        d["as_of_date"] = df["as_of_date"] if "as_of_date" in df else None
        d["table"] = name
        parts.append(d)
    out = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=["label", "source_url", "as_of_date", "table"])
    out["tier"] = out["source_url"].map(lambda u: tier(u) if isinstance(u, str) and u.startswith("http") else "none")
    out["publisher"] = out["source_url"].map(lambda u: urlparse(u).netloc.replace("www.", "") if isinstance(u, str) else "")
    out["bulk"] = out["table"].isin(BULK)
    return out


def summary(f: pd.DataFrame, today: date = None) -> dict:
    today = today or date.today()
    core = f[~f["bulk"]]

    def mix(df, col, order):
        n = max(len(df), 1)
        c = df[col].value_counts()
        return [{"name": k, "count": int(c.get(k, 0)), "pct": 100 * c.get(k, 0) / n} for k in order if c.get(k, 0)]

    checked = pd.to_datetime(core["as_of_date"], errors="coerce")
    age = (pd.Timestamp(today) - checked).dt.days
    by_table = []
    for name, g in f.groupby("table"):
        a = (pd.Timestamp(today) - pd.to_datetime(g["as_of_date"], errors="coerce")).dt.days
        by_table.append({"table": name, "name": PLAIN.get(name, name.replace("_", " ").capitalize()), "rows": int(len(g)), "bulk": name in BULK,
                         **{lab: int((g["label"] == lab).sum()) for lab in LABELS},
                         "last_checked": g["as_of_date"].dropna().max() if g["as_of_date"].notna().any() else "",
                         "oldest_check": g["as_of_date"].dropna().min() if g["as_of_date"].notna().any() else "",
                         "median_age_days": float(a.median()) if a.notna().any() else None})
    return {
        "facts": int(len(core)), "bulk_rows": int(f["bulk"].sum()),
        "with_source": int((core["source_url"].fillna("").str.startswith("http")).sum()),
        "publishers": int(core["publisher"].nunique()), "source_links": int(core["source_url"].nunique()),
        "labels": mix(core, "label", list(LABELS)), "tiers": mix(core, "tier", ["Official", "News", "Research", "Reference"]),
        "checked_90": float((age <= 90).mean() * 100) if age.notna().any() else None,
        "median_age_days": float(age.median()) if age.notna().any() else None,
        "undated": int(checked.isna().sum()),
        "top_publishers": core["publisher"].value_counts().head(10).reset_index().values.tolist(),
        "by_table": sorted(by_table, key=lambda r: (r["bulk"], -r["rows"])),
    }
