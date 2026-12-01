"""Activation planner: build a suggested plan from data already in RISE.

Rules:
- Only suggests what is already in the tables. It never invents partners, athletes or events.
- Every suggestion carries a plain-language reason ("why") and its source link + label.
- Blanks stay blank. Measurement targets are left as '____' for the user to fill in.
- Public info only: partner contact is a public website (validated at load time).
- This is a relevance ranking from our own data, not a valuation and not financial advice.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import pandas as pd

GOALS = ("awareness", "signups", "sales", "community impact")

# Which partner types tend to serve each goal (a simple, editable heuristic).
GOAL_PARTNER_TYPES: dict[str, tuple[str, ...]] = {
    "awareness": ("media", "creator", "DJ/talent", "venue"),
    "signups": ("community org", "nonprofit", "creator", "venue"),
    "sales": ("women-owned business", "venue", "creator"),
    "community impact": ("nonprofit", "community org", "women-owned business"),
}

TIE_WEIGHT = {"hometown": 3, "current team": 3, "college": 2, "past team": 1}

# Measurement checklist templates. Targets are intentionally blank.
CHECKLIST: dict[str, list[dict]] = {
    "awareness": [
        {"metric": "People reached / impressions", "how_to_track": "Platform analytics for posts; media-value report if a vendor is used",
         "renew_drop_rule": "Renew if reach ≥ ____ and cost per 1,000 reached ≤ $____; otherwise change or drop"},
        {"metric": "Branded search / follower lift", "how_to_track": "Compare 4 weeks before vs. 4 weeks after (search trends, follower counts)",
         "renew_drop_rule": "Renew if lift ≥ ____% vs. baseline"},
    ],
    "signups": [
        {"metric": "Sign-ups", "how_to_track": "Unique landing page + UTM links; QR code at the event",
         "renew_drop_rule": "Renew if sign-ups ≥ ____ and cost per sign-up ≤ $____"},
        {"metric": "Sign-up quality (active after 30 days)", "how_to_track": "CRM follow-up at day 30",
         "renew_drop_rule": "Renew if ≥ ____% still active"},
    ],
    "sales": [
        {"metric": "Attributable sales", "how_to_track": "Unique promo code / affiliate link per athlete and partner",
         "renew_drop_rule": "Renew if return on spend ≥ ____x; drop if below ____x for two campaigns"},
        {"metric": "New customers", "how_to_track": "First-time buyers using the code",
         "renew_drop_rule": "Renew if new customers ≥ ____"},
    ],
    "community impact": [
        {"metric": "People served / participants", "how_to_track": "Partner sign-in sheets or registration counts (partner-reported)",
         "renew_drop_rule": "Renew if participants ≥ ____ and partner wants to continue"},
        {"metric": "Participant feedback", "how_to_track": "Short post-event survey (anonymous)",
         "renew_drop_rule": "Renew if ≥ ____% rate the program positively"},
    ],
}
ALWAYS = [
    {"metric": "Baseline before launch", "how_to_track": "Record the starting numbers for every metric above",
     "renew_drop_rule": "Required before judging results"},
    {"metric": "Owner and review date", "how_to_track": "Owner: ____ · Review date: ____",
     "renew_drop_rule": "Decide renew / change / drop at the review date"},
]


@dataclass
class Plan:
    city: str
    goal: str
    industry: str
    event: dict | None
    athletes: pd.DataFrame = field(default_factory=pd.DataFrame)
    partners: pd.DataFrame = field(default_factory=pd.DataFrame)
    events: pd.DataFrame = field(default_factory=pd.DataFrame)
    checklist: pd.DataFrame = field(default_factory=pd.DataFrame)
    notes: list[str] = field(default_factory=list)


def _same_city(a, b) -> bool:
    return isinstance(a, str) and isinstance(b, str) and a.strip().lower() == b.strip().lower()


def suggest_athletes(city: str, industry: str, athletes: pd.DataFrame, ties: pd.DataFrame,
                     athlete_deals: pd.DataFrame, teams: pd.DataFrame) -> pd.DataFrame:
    rows: dict[str, dict] = {}

    def add(aid: str, name: str, weight: int, why: str, src: str, label: str):
        r = rows.setdefault(aid, {"athlete_id": aid, "athlete": name, "tie_score": 0, "why": [], "sources": [], "labels": []})
        r["tie_score"] = max(r["tie_score"], weight)
        r["why"].append(why)
        r["sources"].append(src)
        r["labels"].append(label)

    names = athletes.set_index("id")["name"] if not athletes.empty else pd.Series(dtype=str)
    if not ties.empty:
        for _, t in ties[ties["city"].apply(lambda c: _same_city(c, city))].iterrows():
            if t["athlete_id"] in names.index:
                add(t["athlete_id"], names[t["athlete_id"]], TIE_WEIGHT.get(t["tie_type"], 1),
                    f"{t['tie_type']} tie to {city}", t["source_url"], t["label"])
    # current team's city, derived from the teams table
    if not athletes.empty and not teams.empty:
        team_city = teams.set_index("id")["city"]
        for _, a in athletes.dropna(subset=["team_id"]).iterrows():
            if _same_city(team_city.get(a["team_id"]), city):
                add(a["id"], a["name"], TIE_WEIGHT["current team"], f"plays for a team based in {city} (teams table)",
                    a["source_url"], a["label"])

    out = []
    for aid, r in rows.items():
        ad = athlete_deals[athlete_deals["athlete_id"] == aid] if not athlete_deals.empty else athlete_deals
        same = ad[ad["industry"] == industry] if not ad.empty else ad
        fit = min(len(same), 3)
        why = list(dict.fromkeys(r["why"]))
        if len(same):
            brands = ", ".join(sorted(same["brand"].astype(str).unique()))
            why.append(f"{len(same)} existing {industry} deal(s) ({brands}): shows fit, but check exclusivity")
            r["sources"] += list(same["source_url"])
            r["labels"] += list(same["label"])
        elif not ad.empty:
            why.append(f"no {industry} deals on record (open category)")
        else:
            why.append("no brand deals on record")
        out.append({
            "athlete": r["athlete"], "athlete_id": aid, "relevance": r["tie_score"] + fit,
            "why": "; ".join(why), "labels": ", ".join(sorted(set(r["labels"]))),
            "sources": " ".join(dict.fromkeys(r["sources"])),
        })
    df = pd.DataFrame(out, columns=["athlete", "athlete_id", "relevance", "why", "labels", "sources"])
    return df.sort_values(["relevance", "athlete"], ascending=[False, True]).reset_index(drop=True)


def suggest_partners(city: str, goal: str, industry: str, partners: pd.DataFrame) -> pd.DataFrame:
    cols = ["type", "name", "focus_area", "industry", "contact_url", "why", "label", "source_url"]
    if partners.empty:
        return pd.DataFrame(columns=cols)
    p = partners[partners["city"].apply(lambda c: _same_city(c, city))].copy()
    if p.empty:
        return pd.DataFrame(columns=cols)
    good_types = GOAL_PARTNER_TYPES.get(goal, ())

    def why(r):
        reasons = [f"based in {city}"]
        if r["type"] in good_types:
            reasons.append(f"{r['type']} fits the {goal} goal")
        if r.get("industry") == industry:
            reasons.append(f"same industry ({industry})")
        return "; ".join(reasons)

    p["why"] = p.apply(why, axis=1)
    p["_rank"] = p["type"].isin(good_types).astype(int) * 2 + (p["industry"] == industry).astype(int)
    p = p.sort_values(["_rank", "type", "name"], ascending=[False, True, True])
    return p[cols].reset_index(drop=True)


def suggest_events(city: str, events: pd.DataFrame, event_id: str | None, today: date | None = None) -> pd.DataFrame:
    cols = ["name", "date", "type", "venue", "why", "label", "source_url"]
    if events.empty:
        return pd.DataFrame(columns=cols)
    today = today or date.today()
    e = events[events["city"].apply(lambda c: _same_city(c, city))].copy()
    if e.empty:
        return pd.DataFrame(columns=cols)
    d = pd.to_datetime(e["date"], errors="coerce")
    e["_upcoming"] = d >= pd.Timestamp(today)
    e["_chosen"] = e["id"] == event_id if event_id else False
    e["why"] = e.apply(lambda r: "; ".join(
        (["selected event"] if r["_chosen"] else [])
        + [f"in {city}", "upcoming" if r["_upcoming"] else "already happened (for reference)"]), axis=1)
    e = e.sort_values(["_chosen", "_upcoming", "date"], ascending=[False, False, True])
    return e[cols].reset_index(drop=True)


def checklist(goal: str) -> pd.DataFrame:
    items = [{"goal": goal, **i} for i in CHECKLIST.get(goal, [])] + [{"goal": "all", **i} for i in ALWAYS]
    return pd.DataFrame(items, columns=["goal", "metric", "how_to_track", "renew_drop_rule"])


def build_plan(city: str, goal: str, industry: str, event_id: str | None, tables: dict[str, pd.DataFrame]) -> Plan:
    ev = None
    if event_id and not tables["events"].empty:
        m = tables["events"][tables["events"]["id"] == event_id]
        ev = m.iloc[0].to_dict() if not m.empty else None
    plan = Plan(city=city, goal=goal, industry=industry, event=ev)
    plan.athletes = suggest_athletes(city, industry, tables["athletes"], tables["athlete_city_ties"],
                                     tables["athlete_deals"], tables["teams"])
    plan.partners = suggest_partners(city, goal, industry, tables["local_partners"])
    plan.events = suggest_events(city, tables["events"], event_id)
    plan.checklist = checklist(goal)
    if plan.athletes.empty:
        plan.notes.append(f"No athletes with a recorded tie to {city}. Add rows to athlete_city_ties.")
    if plan.partners.empty:
        plan.notes.append(f"No local partners recorded in {city}. Add rows to local_partners (public info only).")
    if plan.events.empty:
        plan.notes.append(f"No events recorded in {city}. Add rows to events.")
    return plan
