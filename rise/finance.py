"""Revenue multiples: a published valuation divided by a published revenue figure.

Both inputs are someone else's published numbers (labeled Reported). The division is RISE's own arithmetic, so every
multiple is labeled ESTIMATE and carries its method and both source links. Nothing is filled in: no revenue, no multiple.
"""

from __future__ import annotations

import pandas as pd

METHOD = ("Multiple = the outlet's team valuation ÷ the same outlet's revenue estimate from the same list. "
          "The revenue is for the season before the list year.")


def multiples(valuations: pd.DataFrame, revenue: pd.DataFrame, teams: pd.DataFrame) -> pd.DataFrame:
    """One row per (team, outlet, list year) where both a valuation and a revenue figure were published."""
    cols = ["team_id", "team", "outlet", "year", "value_usd", "revenue_usd", "multiple", "value_source", "revenue_source", "label", "method"]
    if valuations is None or revenue is None or valuations.empty or revenue.empty:
        return pd.DataFrame(columns=cols)
    v = valuations.dropna(subset=["value_usd"])[["team_id", "outlet", "year", "value_usd", "source_url"]].rename(columns={"source_url": "value_source"})
    r = revenue.dropna(subset=["revenue_usd", "team_id"])[["team_id", "outlet", "year", "revenue_usd", "source_url"]].rename(columns={"source_url": "revenue_source"})
    m = v.merge(r, on=["team_id", "outlet", "year"])
    m = m[m["revenue_usd"] > 0]
    m["multiple"] = m["value_usd"] / m["revenue_usd"]
    m["team"] = m["team_id"].map(dict(zip(teams["id"], teams["name"])))
    m["label"], m["method"] = "ESTIMATE", METHOD
    return m[cols].sort_values(["year", "outlet", "multiple"], ascending=[False, True, False]).reset_index(drop=True)


def deal_multiple(team_id, deal_date: str, valuation_usd, revenue: pd.DataFrame, outlet: str = "Sportico"):
    """What a deal's stated valuation works out to as a multiple of the latest revenue estimate published by then.

    Returns None unless the deal states a valuation and a revenue estimate exists for the season before the deal year
    (or the one before that). Never extrapolates revenue.
    """
    if revenue is None or revenue.empty or pd.isna(valuation_usd) or not isinstance(team_id, str) or not isinstance(deal_date, str):
        return None
    deal_year = int(deal_date[:4])
    r = revenue[(revenue["team_id"] == team_id) & (revenue["outlet"] == outlet)].dropna(subset=["revenue_usd"])
    # a list published in year Y carries revenue for season Y-1: for a deal in year D use list D (season D-1), else list D-1
    for list_year in (deal_year, deal_year - 1):
        hit = r[r["year"] == list_year]
        if not hit.empty and hit["revenue_usd"].iloc[0] > 0:
            rev = float(hit["revenue_usd"].iloc[0])
            return {"multiple": float(valuation_usd) / rev, "revenue_usd": rev, "season": list_year - 1, "outlet": outlet,
                    "revenue_source": hit["source_url"].iloc[0], "label": "ESTIMATE",
                    "method": f"Deal valuation ÷ {outlet}'s revenue estimate for the {list_year - 1} season."}
    return None
