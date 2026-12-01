"""Deal price checker: show comparable CITED deals and their range. Never invents a price.

- Comparables are deals already in RISE that have a disclosed value_usd.
- If there are no comparables, the result is empty. Nothing is estimated or filled in.
- Output is the comparables themselves plus their low–high range; not a recommended price and not advice.
"""

from __future__ import annotations

import pandas as pd

COLS = ["deal_kind", "partner", "counterparty", "industry", "deal_type", "value_usd", "start_date", "term",
        "label", "source_url"]


def combined_deals(deals: pd.DataFrame, athlete_deals: pd.DataFrame, teams: pd.DataFrame,
                   athletes: pd.DataFrame) -> pd.DataFrame:
    """Team/league deals and athlete deals in one table. Blank values stay blank."""
    frames = []
    team_names = teams.set_index("id")["name"] if not teams.empty else pd.Series(dtype=str)
    if not deals.empty:
        frames.append(pd.DataFrame({
            "deal_kind": "team / league deal", "partner": deals["partner"],
            "counterparty": deals["team_id"].map(team_names).fillna("League: " + deals["league"].fillna("")),
            "industry": deals["industry"], "deal_type": deals["deal_type"], "value_usd": deals["value_usd"],
            "start_date": deals["start_date"], "term": deals["term"], "label": deals["label"],
            "source_url": deals["source_url"],
        }))
    if not athlete_deals.empty:
        names = athletes.set_index("id")["name"] if not athletes.empty else pd.Series(dtype=str)
        frames.append(pd.DataFrame({
            "deal_kind": "athlete deal", "partner": athlete_deals["brand"],
            "counterparty": athlete_deals["athlete_id"].map(names),
            "industry": athlete_deals["industry"], "deal_type": athlete_deals["deal_type"],
            "value_usd": athlete_deals["value_usd"], "start_date": athlete_deals["start_date"], "term": None,
            "label": athlete_deals["label"], "source_url": athlete_deals["source_url"],
        }))
    if not frames:
        return pd.DataFrame(columns=COLS)
    return pd.concat(frames, ignore_index=True)[COLS]


def find_comparables(all_deals: pd.DataFrame, deal_kind: str | None, industry: str | None,
                     deal_type: str | None) -> pd.DataFrame:
    """Deals with a disclosed value that match every filter given (None = don't filter on it)."""
    c = all_deals[all_deals["value_usd"].notna()] if not all_deals.empty else all_deals
    if c.empty:
        return c
    if deal_kind:
        c = c[c["deal_kind"] == deal_kind]
    if industry:
        c = c[c["industry"] == industry]
    if deal_type:
        c = c[c["deal_type"].str.lower() == deal_type.lower()]
    return c.sort_values("value_usd", ascending=False).reset_index(drop=True)


def range_summary(comps: pd.DataFrame) -> dict | None:
    """Low–high of the comparables (plus the middle half when there are 4+). None when there are none."""
    if comps.empty:
        return None
    v = comps["value_usd"].astype(float)
    out = {"count": int(len(v)), "low": float(v.min()), "high": float(v.max()), "mid_low": None, "mid_high": None}
    if len(v) >= 4:
        out["mid_low"], out["mid_high"] = float(v.quantile(0.25)), float(v.quantile(0.75))
    return out


def position(proposed: float, summary: dict) -> str:
    if proposed < summary["low"]:
        return "below the comparable range"
    if proposed > summary["high"]:
        return "above the comparable range"
    return "inside the comparable range"
