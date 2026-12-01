"""'What changed since': rows across all tables dated on or after a chosen day.

A row counts as changed when its as_of_date, source_date (or its own date, for news) is on or after
the chosen day. RISE rebuilds from CSVs on each load, so this is based on the dates you enter,
not on an edit history.
"""

from __future__ import annotations

from datetime import date

import pandas as pd

DATE_COLS = ("as_of_date", "source_date", "date")


def changed_since(tables: dict[str, pd.DataFrame], since: date) -> dict[str, pd.DataFrame]:
    out: dict[str, pd.DataFrame] = {}
    cutoff = pd.Timestamp(since)
    for name, df in tables.items():
        if df.empty or name in ("sources", "fan_interest"):
            continue
        cols = [c for c in DATE_COLS if c in df.columns and not (name == "events" and c == "date")]
        if not cols:
            continue
        latest = pd.concat([pd.to_datetime(df[c], errors="coerce") for c in cols], axis=1).max(axis=1)
        hit = df[latest >= cutoff].copy()
        if not hit.empty:
            hit.insert(1, "changed_on", latest[latest >= cutoff].dt.date)
            out[name] = hit.sort_values("changed_on", ascending=False)
    return out


def watch_hits(news: pd.DataFrame, watchlist: list[str]) -> pd.DataFrame:
    """News items whose entity, headline or summary mentions anything on the watchlist."""
    if news.empty or not watchlist:
        return news.iloc[0:0]
    text = (news["entity"].fillna("") + " " + news["headline"].fillna("") + " " + news["summary"].fillna("")).str.lower()
    mask = pd.Series(False, index=news.index)
    for w in watchlist:
        mask |= text.str.contains(w.lower(), regex=False)
    return news[mask]
