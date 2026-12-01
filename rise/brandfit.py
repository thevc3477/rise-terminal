"""Brand fit score: rank athletes, teams and events for a brand's industry, city and goal.

The score is a simple, fully visible sum:  score = Σ (component points × goal weight).
Every component and weight is shown next to the result. It ranks only what is recorded in RISE.
It is a relevance ranking, not a valuation and not advice.
"""

from __future__ import annotations

from datetime import date

import pandas as pd

from .planner import TIE_WEIGHT

# How much each component counts for each goal (edit freely; shown in the app).
GOAL_WEIGHTS: dict[str, dict[str, float]] = {
    "awareness":        {"city": 1.0, "industry": 1.0, "reach": 2.0},
    "signups":          {"city": 1.5, "industry": 1.0, "reach": 1.5},
    "sales":            {"city": 1.0, "industry": 2.0, "reach": 1.0},
    "community impact": {"city": 2.0, "industry": 1.0, "reach": 1.0},
}
GOAL_EVENT_TYPES: dict[str, tuple[str, ...]] = {
    "awareness": ("WNBA game", "All-Star", "festival"),
    "signups": ("festival", "community event", "WNBA game"),
    "sales": ("WNBA game", "All-Star", "festival"),
    "community impact": ("community event",),
}


def _same(a, b) -> bool:
    return isinstance(a, str) and isinstance(b, str) and a.strip().lower() == b.strip().lower()


def _tercile_points(values: pd.Series) -> pd.Series:
    """0, 1 or 2 points by rank within the values we have. Missing values get 0."""
    pts = pd.Series(0, index=values.index, dtype=int)
    have = values.dropna()
    if have.empty:
        return pts
    if len(have) == 1:
        pts[have.index] = 1
        return pts
    pct = have.rank(pct=True)
    pts[pct.index] = pd.cut(pct, [0, 1 / 3, 2 / 3, 1.0], labels=[0, 1, 2], include_lowest=True).astype(int)
    return pts


def _finish(rows: list[dict], goal: str) -> pd.DataFrame:
    cols = ["name", "score", "city_pts", "industry_pts", "reach_pts", "why", "labels", "sources"]
    if not rows:
        return pd.DataFrame(columns=cols)
    w = GOAL_WEIGHTS[goal]
    df = pd.DataFrame(rows)
    df["score"] = df["city_pts"] * w["city"] + df["industry_pts"] * w["industry"] + df["reach_pts"] * w["reach"]
    return df.sort_values(["score", "name"], ascending=[False, True])[cols].reset_index(drop=True)


def rank_athletes(industry: str, city: str | None, goal: str, athletes: pd.DataFrame, ties: pd.DataFrame,
                  athlete_deals: pd.DataFrame, teams: pd.DataFrame) -> pd.DataFrame:
    if athletes.empty:
        return _finish([], goal)
    reach = _tercile_points(athletes.set_index("id")["social_followers"])
    team_city = teams.set_index("id")["city"] if not teams.empty else pd.Series(dtype=str)
    rows = []
    for _, a in athletes.iterrows():
        why, sources, labels = [], [a["source_url"]], [a["label"]]
        city_pts = 0
        if city:
            t = ties[(ties["athlete_id"] == a["id"]) & ties["city"].apply(lambda c: _same(c, city))] if not ties.empty else ties
            for _, tr in t.iterrows():
                if TIE_WEIGHT.get(tr["tie_type"], 1) > city_pts:
                    city_pts = TIE_WEIGHT.get(tr["tie_type"], 1)
                why.append(f"{tr['tie_type']} tie to {city}")
                sources.append(tr["source_url"]); labels.append(tr["label"])
            if _same(team_city.get(a["team_id"]), city):
                city_pts = max(city_pts, TIE_WEIGHT["current team"])
                why.append(f"plays for a team based in {city}")
            if city_pts == 0:
                why.append(f"no recorded tie to {city}")
        d = athlete_deals[(athlete_deals["athlete_id"] == a["id"]) & (athlete_deals["industry"] == industry)] \
            if not athlete_deals.empty else athlete_deals
        industry_pts = min(len(d), 2)
        if len(d):
            why.append(f"{len(d)} {industry} deal(s) on record ({', '.join(sorted(d['brand'].astype(str).unique()))}); check exclusivity")
            sources += list(d["source_url"]); labels += list(d["label"])
        else:
            why.append(f"no {industry} deals on record")
        r = int(reach.get(a["id"], 0))
        why.append("no follower data" if pd.isna(a["social_followers"])
                   else f"{int(a['social_followers']):,} followers ({['lower', 'middle', 'top'][r]} third of athletes in RISE)")
        rows.append({"name": a["name"], "city_pts": city_pts, "industry_pts": industry_pts, "reach_pts": r,
                     "why": "; ".join(why), "labels": ", ".join(sorted(set(labels))),
                     "sources": " ".join(dict.fromkeys(sources))})
    return _finish(rows, goal)


def rank_teams(industry: str, city: str | None, goal: str, teams: pd.DataFrame, deals: pd.DataFrame,
               fan_interest: pd.DataFrame) -> pd.DataFrame:
    if teams.empty:
        return _finish([], goal)
    pv = fan_interest[fan_interest["metric"] == "wikipedia_pageviews"].groupby("entity")["value"].mean() \
        if not fan_interest.empty else pd.Series(dtype=float)
    reach = _tercile_points(teams.set_index("id")["name"].map(pv))
    rows = []
    for _, t in teams.iterrows():
        why, sources, labels = [], [t["source_url"]], [t["label"]]
        city_pts = 0
        if city:
            city_pts = 3 if _same(t["city"], city) else 0
            why.append(f"based in {city}" if city_pts else f"not based in {city}")
        d = deals[(deals["team_id"] == t["id"]) & (deals["industry"] == industry)] if not deals.empty else deals
        industry_pts = min(len(d), 2)
        if len(d):
            why.append(f"{len(d)} {industry} partner(s) on record ({', '.join(sorted(d['partner'].astype(str).unique()))}); category may be taken")
            sources += list(d["source_url"]); labels += list(d["label"])
        else:
            why.append(f"no {industry} partners on record (category may be open)")
        r = int(reach.get(t["id"], 0))
        avg = pv.get(t["name"])
        why.append("no pageview data" if avg is None or pd.isna(avg)
                   else f"avg {avg:,.0f} daily Wikipedia pageviews ({['lower', 'middle', 'top'][r]} third of teams in RISE)")
        rows.append({"name": t["name"], "city_pts": city_pts, "industry_pts": industry_pts, "reach_pts": r,
                     "why": "; ".join(why), "labels": ", ".join(sorted(set(labels))),
                     "sources": " ".join(dict.fromkeys(sources))})
    return _finish(rows, goal)


def rank_events(city: str | None, goal: str, events: pd.DataFrame, today: date | None = None) -> pd.DataFrame:
    """Events: city match (3) + event type fits the goal (2) + upcoming (1). Industry does not apply."""
    cols = ["name", "date", "type", "score", "city_pts", "goal_fit_pts", "upcoming_pts", "why", "label", "source_url"]
    if events.empty:
        return pd.DataFrame(columns=cols)
    today = today or date.today()
    rows = []
    for _, e in events.iterrows():
        why = []
        city_pts = 0
        if city:
            city_pts = 3 if _same(e["city"], city) else 0
            why.append(f"in {city}" if city_pts else f"in {e['city']}, not {city}")
        fit = 2 if e["type"] in GOAL_EVENT_TYPES.get(goal, ()) else 0
        why.append(f"{e['type']} {'fits' if fit else 'is not a typical fit for'} the {goal} goal")
        d = pd.to_datetime(e["date"], errors="coerce")
        up = 1 if pd.notna(d) and d >= pd.Timestamp(today) else 0
        why.append("upcoming" if up else "already happened")
        rows.append({"name": e["name"], "date": e["date"], "type": e["type"], "score": city_pts + fit + up,
                     "city_pts": city_pts, "goal_fit_pts": fit, "upcoming_pts": up, "why": "; ".join(why),
                     "label": e["label"], "source_url": e["source_url"]})
    return pd.DataFrame(rows).sort_values(["score", "date"], ascending=[False, True])[cols].reset_index(drop=True)
