"""Athlete value: an ESTIMATE *range* built from several separate methods.

Design rules:
- Never output a single "true worth" number. Every result is a low–high range labeled ESTIMATE.
- Show every input next to the result so anyone can check the math.
- Each method stands alone; the final ranges show how much the methods agree or disagree.
- Multipliers live in data/athlete_value_assumptions.csv. Defaults there are PLACEHOLDERS, and the
  app warns whenever a placeholder is used.

Methods (each gives an annual commercial-value range in USD):
  cited_media : min–max of off-court / endorsement earnings published by media outlets for the most
                recent period (no multipliers needed); other cited figures are shown but not used
  deals       : disclosed deal values + undisclosed deals × per-deal range
  social      : social followers × $-per-follower range
  attention   : average daily Wikipedia pageviews × 365 × $-per-pageview range
Results:
  wide range  = lowest method low  → highest method high (everything we know)
  core range  = median of method lows → median of method highs (where methods cluster)
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from statistics import median

import pandas as pd

ASSUMPTIONS_PATH = Path(__file__).resolve().parent.parent / "data" / "athlete_value_assumptions.csv"
REQUIRED_KEYS = ("usd_per_follower", "usd_per_pageview", "usd_per_undisclosed_deal")


@dataclass
class Assumption:
    key: str
    low: float
    high: float
    unit: str
    is_placeholder: bool
    note: str


def load_assumptions(path: Path = ASSUMPTIONS_PATH) -> dict[str, Assumption]:
    out: dict[str, Assumption] = {}
    with path.open(newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            key = (r.get("key") or "").strip()
            if not key:
                continue
            low, high = float(r["low"]), float(r["high"])
            if low < 0 or high < low:
                raise ValueError(f"assumption {key}: need 0 <= low <= high")
            out[key] = Assumption(key, low, high, (r.get("unit") or "").strip(),
                                  (r.get("is_placeholder") or "").strip().lower() in ("yes", "true", "1"),
                                  (r.get("note") or "").strip())
    missing = [k for k in REQUIRED_KEYS if k not in out]
    if missing:
        raise ValueError(f"missing assumptions: {missing}")
    return out


def _num(v) -> float | None:
    return None if v is None or pd.isna(v) else float(v)


def method_ranges(inputs: dict, a: dict[str, Assumption]) -> dict[str, tuple[float, float, bool]]:
    """Return {method: (low, high, uses_placeholder)} for every method that has enough inputs."""
    out: dict[str, tuple[float, float, bool]] = {}

    cmin, cmax = _num(inputs.get("cited_value_min_usd")), _num(inputs.get("cited_value_max_usd"))
    if cmin is not None and cmax is not None:
        out["cited_media"] = (cmin, cmax, False)

    deal_count = int(inputs.get("deal_count") or 0)
    if deal_count:
        disclosed_n = int(inputs.get("disclosed_deal_count") or 0)
        disclosed_total = _num(inputs.get("disclosed_deal_total_usd")) or 0.0
        undisclosed = deal_count - disclosed_n
        per = a["usd_per_undisclosed_deal"]
        out["deals"] = (disclosed_total + undisclosed * per.low,
                        disclosed_total + undisclosed * per.high,
                        undisclosed > 0 and per.is_placeholder)

    followers = _num(inputs.get("social_followers"))
    if followers and a["usd_per_follower"].high > 0:
        per = a["usd_per_follower"]
        out["social"] = (followers * per.low, followers * per.high, per.is_placeholder)

    pv = _num(inputs.get("avg_daily_pageviews"))
    if pv and a["usd_per_pageview"].high > 0:      # 0 to 0 means the method is switched off
        per = a["usd_per_pageview"]
        out["attention"] = (pv * 365 * per.low, pv * 365 * per.high, per.is_placeholder)

    return out


def estimate_table(inputs_df: pd.DataFrame, a: dict[str, Assumption]) -> pd.DataFrame:
    """One row per athlete: inputs, each method's range, wide + core ESTIMATE ranges. No point estimate."""
    rows = []
    for _, r in inputs_df.iterrows():
        inp = r.to_dict()
        m = method_ranges(inp, a)
        row = {
            "athlete_id": inp["athlete_id"], "athlete": inp["athlete"], "label": "ESTIMATE",
            # inputs, shown as-is
            "deal_count": int(inp.get("deal_count") or 0),
            "disclosed_deal_total_usd": _num(inp.get("disclosed_deal_total_usd")),
            "social_followers": _num(inp.get("social_followers")),
            "avg_daily_pageviews": _num(inp.get("avg_daily_pageviews")),
            "pageview_days": int(inp.get("pageview_days") or 0),
            "cited_value_count": int(inp.get("cited_value_count") or 0),
            "cited_value_min_usd": _num(inp.get("cited_value_min_usd")),
            "cited_value_max_usd": _num(inp.get("cited_value_max_usd")),
        }
        for name in ("cited_media", "deals", "social", "attention"):
            lo_hi = m.get(name)
            row[f"{name}_low"] = lo_hi[0] if lo_hi else None
            row[f"{name}_high"] = lo_hi[1] if lo_hi else None
        row["methods_used"] = len(m)
        row["uses_placeholder"] = any(v[2] for v in m.values())
        if m:
            lows, highs = [v[0] for v in m.values()], [v[1] for v in m.values()]
            row["wide_low"], row["wide_high"] = min(lows), max(highs)
            row["core_low"], row["core_high"] = median(lows), median(highs)
        else:
            row["wide_low"] = row["wide_high"] = row["core_low"] = row["core_high"] = None
        rows.append(row)
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- trend over time
def _d(v):
    return pd.to_datetime(v, errors="coerce")


def inputs_as_of(athlete: dict, as_of: pd.Timestamp, athlete_deals: pd.DataFrame, cited: pd.DataFrame,
                 fan_interest: pd.DataFrame, pageview_window_days: int = 90) -> dict:
    """The same inputs as the athlete_value_inputs view, but only using rows dated on or before `as_of`.

    Rows with no date at all are left out of the trend (we can't place them in time).
    Followers: the latest fan_interest row with metric 'social_followers' for this athlete, else the
    athletes.csv snapshot if it is dated on or before `as_of`.
    """
    aid, name = athlete["id"], athlete["name"]
    out = {"athlete_id": aid, "athlete": name}

    d = athlete_deals[athlete_deals["athlete_id"] == aid] if not athlete_deals.empty else athlete_deals
    if not d.empty:
        when = _d(d["start_date"]).fillna(_d(d["as_of_date"]))
        d = d[when <= as_of]
    out["deal_count"] = len(d)
    out["disclosed_deal_count"] = int(d["value_usd"].notna().sum()) if len(d) else 0
    out["disclosed_deal_total_usd"] = float(d["value_usd"].sum()) if len(d) and d["value_usd"].notna().any() else None

    c = cited[cited["athlete_id"] == aid] if not cited.empty else cited
    if not c.empty:
        # same rule as the athlete_value_inputs view: off-court / endorsement figures, most recent period only
        c = c[c["metric"].str.lower().str.contains("off-court|endorsement", regex=True, na=False)]
    if not c.empty:
        when = _d(c["as_of_date"]).fillna(_d(c["source_date"]))
        c = c[when <= as_of]
        when = when[when <= as_of]
        if len(c):
            c = c[when == when.max()]
    out["cited_value_count"] = len(c)
    out["cited_value_min_usd"] = float(c["value_usd"].min()) if len(c) else None
    out["cited_value_max_usd"] = float(c["value_usd"].max()) if len(c) else None

    f = fan_interest[fan_interest["entity"] == name] if not fan_interest.empty else fan_interest
    pv = f[f["metric"] == "wikipedia_pageviews"] if not f.empty else f
    if not pv.empty:
        when = _d(pv["date"])
        pv = pv[(when <= as_of) & (when > as_of - pd.Timedelta(days=pageview_window_days))]
    out["avg_daily_pageviews"] = float(pv["value"].mean()) if len(pv) else None
    out["pageview_days"] = len(pv)

    followers = None
    sf = f[f["metric"] == "social_followers"] if not f.empty else f
    if not sf.empty:
        sf = sf.assign(_when=_d(sf["date"]))
        sf = sf[sf["_when"] <= as_of].sort_values("_when")
        if len(sf):
            followers = float(sf.iloc[-1]["value"])
    if followers is None and athlete.get("social_followers") is not None and not pd.isna(athlete.get("social_followers")):
        snap = _d(athlete.get("as_of_date"))
        if pd.notna(snap) and snap <= as_of:
            followers = float(athlete["social_followers"])
    out["social_followers"] = followers
    return out


def estimate_trend(athlete: dict, athlete_deals: pd.DataFrame, cited: pd.DataFrame, fan_interest: pd.DataFrame,
                   a: dict[str, Assumption], max_points: int = 36) -> pd.DataFrame:
    """Monthly ESTIMATE ranges for one athlete, from the first dated input to the latest. Ranges only."""
    aid, name = athlete["id"], athlete["name"]
    dates = [_d(athlete.get("as_of_date"))]
    if not athlete_deals.empty:
        d = athlete_deals[athlete_deals["athlete_id"] == aid]
        dates += list(_d(d["start_date"]).fillna(_d(d["as_of_date"])))
    if not cited.empty:
        c = cited[cited["athlete_id"] == aid]
        dates += list(_d(c["as_of_date"]).fillna(_d(c["source_date"])))
    if not fan_interest.empty:
        dates += list(_d(fan_interest[fan_interest["entity"] == name]["date"]))
    dates = [x for x in dates if pd.notna(x)]
    if not dates:
        return pd.DataFrame()
    first, last = min(dates), max(dates)
    points = list(pd.date_range(first, last, freq="ME"))
    if not points or points[-1] < last:
        points.append(last)
    points = points[-max_points:]

    rows = []
    for p in points:
        inp = inputs_as_of(athlete, p, athlete_deals, cited, fan_interest)
        est = estimate_table(pd.DataFrame([inp]), a).iloc[0]
        if est["methods_used"] == 0:
            continue
        rows.append({"date": p, "methods_used": int(est["methods_used"]),
                     "wide_low": est["wide_low"], "wide_high": est["wide_high"],
                     "core_low": est["core_low"], "core_high": est["core_high"],
                     "deal_count": inp["deal_count"], "social_followers": inp["social_followers"],
                     "avg_daily_pageviews": inp["avg_daily_pageviews"], "cited_value_count": inp["cited_value_count"]})
    return pd.DataFrame(rows)
