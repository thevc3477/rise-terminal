"""Sponsor renewal pack: one page a team can hand a partner, built only from public, sourced numbers.

Every figure carries its label and a source link. Nothing private is in here: no impressions, no sales, no CRM data.
Where RISE has nothing, the section says so instead of filling the gap. The fan momentum figure is a model ESTIMATE.
"""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from .reports import Item, Report


def _season_gate(games: pd.DataFrame, team_id: str, year: int) -> dict:
    g = games[(games["team_id"] == team_id) & (games["home_away"] == "home") & (games["phase"] == "regular season")
              & games["date"].str.startswith(str(year))]
    g = g.assign(attendance=pd.to_numeric(g.get("attendance"), errors="coerce")).dropna(subset=["attendance"])
    if g.empty:
        return {}
    top = g.loc[g["attendance"].idxmax()]
    main = g["venue"].mode().iloc[0] if "venue" in g and g["venue"].notna().any() else ""
    at_main = g[g["venue"] == main] if main else g
    return {"season": year, "games": int(len(g)), "average": float(g["attendance"].mean()), "total": int(g["attendance"].sum()),
            "biggest": int(top["attendance"]), "biggest_date": top["date"], "biggest_opponent": top["opponent"],
            "venue": main, "main_games": int(len(at_main)), "main_average": float(at_main["attendance"].mean()) if len(at_main) else None,
            "other_venues": [(v, int(len(d)), float(d["attendance"].mean())) for v, d in g[g["venue"] != main].groupby("venue")] if main else [],
            "source_url": g["source_url"].iloc[0], "per_game": g[["date", "opponent", "attendance"]].sort_values("date")}


def renewal_pack(team_id: str, t: dict, games: pd.DataFrame = None, tape: pd.DataFrame = None,
                 estimates: pd.DataFrame = None, model_report: dict = None, today: date = None) -> dict:
    """Everything the page and the PDF need for one team. Sections with no data come back empty, never invented."""
    today = today or date.today()
    team = t["teams"][t["teams"]["id"] == team_id].iloc[0]
    name = team["name"]
    pack = {"team_id": team_id, "team": name, "prepared": today.isoformat()}

    # ---- attendance (announced crowds at home regular-season games)
    pack["gate"], pack["gate_prev"] = {}, {}
    if games is not None and not games.empty and "attendance" in games:
        years = sorted({int(d[:4]) for d in games[games["team_id"] == team_id]["date"]}, reverse=True)
        for y in years:
            cur = _season_gate(games, team_id, y)
            if cur:
                pack["gate"], pack["gate_prev"] = cur, _season_gate(games, team_id, y - 1)
                break
    if pack["gate"]:
        cap = t["arena_facts"][(t["arena_facts"]["team_id"] == team_id) & (t["arena_facts"]["fact"] == "capacity")]
        cap = cap[cap["arena_name"] == pack["gate"]["venue"]] if not cap.empty and (cap["arena_name"] == pack["gate"]["venue"]).any() else cap.iloc[0:0]
        if not cap.empty and pd.notna(cap["value"].iloc[0]) and cap["value"].iloc[0] > 0:
            pack["gate"]["capacity"] = float(cap["value"].iloc[0])
            pack["gate"]["capacity_source"] = cap["source_url"].iloc[0]
            # ESTIMATE: RISE's division. Only games at the home arena count: a night at a bigger building is not "seats filled" here.
            pack["gate"]["fill_pct"] = 100 * (pack["gate"]["main_average"] or pack["gate"]["average"]) / pack["gate"]["capacity"]

    # ---- national TV audiences for games involving the team
    tv = t["tv_audiences"]
    tv = tv[tv["teams"].fillna("").str.contains(name, regex=False) & tv["avg_viewers"].notna()].sort_values("avg_viewers", ascending=False)
    pack["tv"] = tv

    # ---- fan interest: Wikipedia page views, last 30 days against the 30 before, and rank among teams
    fi = t["fan_interest"]
    pv = fi[fi["metric"] == "wikipedia_pageviews"]
    pack["views"] = {}
    if not pv.empty:
        last = pv["date"].max()
        d30 = (date.fromisoformat(last) - timedelta(days=29)).isoformat()
        d60 = (date.fromisoformat(last) - timedelta(days=59)).isoformat()
        team_names = set(t["teams"]["name"])
        recent = pv[(pv["date"] >= d30) & pv["entity"].isin(team_names)].groupby("entity")["value"].mean().sort_values(ascending=False)
        mine = pv[pv["entity"] == name]
        if name in recent.index:
            prev = mine[(mine["date"] >= d60) & (mine["date"] < d30)]["value"].mean()
            pack["views"] = {"avg_30": float(recent[name]), "prev_30": float(prev) if pd.notna(prev) else None,
                             "rank": int(list(recent.index).index(name) + 1), "of": int(len(recent)), "through": last,
                             "source_url": mine["source_url"].iloc[-1],
                             "series": mine[mine["date"] >= (date.fromisoformat(last) - timedelta(days=179)).isoformat()][["date", "value"]]}

    # ---- fan momentum: the model's ESTIMATE for the next 7 days
    pack["momentum"] = {}
    if estimates is not None and not estimates.empty and model_report:
        e = estimates[estimates["entity"] == name]
        if not e.empty:
            e = e.iloc[0]
            pack["momentum"] = {"low": float(e["estimate_low"]), "high": float(e["estimate_high"]), "mid": float(e["estimate_next_7_day_avg"]),
                                "last": float(e["last_7_day_avg"]), "change_pct": float(e["estimate_change_pct"]),
                                "through": e["data_through"], "confidence": model_report.get("confidence", "Low"),
                                "months_won": model_report.get("months_won"), "months": len(model_report.get("by_month", []))}

    # ---- news mentions in the last 90 days
    pack["news"] = {}
    if tape is not None and not tape.empty:
        since = (today - timedelta(days=90)).isoformat()
        mine = tape[(tape["date"] >= since) & tape["teams"].map(lambda ts: name in ts)]
        pack["news"] = {"count": int(len(mine)), "business": int(mine["business"].sum()), "outlets": int(mine["publisher"].nunique()) if "publisher" in mine else 0,
                        "top": mine[mine["business"]].sort_values("date", ascending=False).head(3)}

    # ---- players: published follower counts for the roster on record
    ath = t["athletes"][t["athletes"]["team_id"] == team_id]
    ath = ath[ath["social_followers"].notna()].sort_values("social_followers", ascending=False)
    pack["players"] = ath

    # ---- partners already on record
    pack["partners"] = t["deals"][t["deals"]["team_id"] == team_id]
    return pack


def _n(v) -> str:
    return f"{v:,.0f}"


def to_report(pack: dict, partner: str = "") -> Report:
    """The same pack as a one-page brief (for the PDF and Markdown downloads)."""
    r = Report(f"Sponsor renewal pack: {pack['team']}", ("Prepared for " + partner + " | " if partner else "") + "Public, sourced numbers only")
    g = pack["gate"]
    items = []
    if g:
        items.append(Item(f"{g['season']} home attendance: ", f"average {_n(g['average'])} over {g['games']} regular-season home games; "
                          f"total {_n(g['total'])}; biggest crowd {_n(g['biggest'])} ({g['biggest_date']} v {g['biggest_opponent']}) (Reported)", g["source_url"]))
        p = pack["gate_prev"]
        if p:
            items.append(Item(f"Change from {p['season']}: ", f"{100 * (g['average'] / p['average'] - 1):+.0f}% (average was {_n(p['average'])}) (Reported)", p["source_url"]))
        if g.get("fill_pct"):
            items.append(Item("Share of seats filled: ", f"about {g['fill_pct']:.0f}% of {_n(g['capacity'])} at {g['venue']} "
                              f"(ESTIMATE: average crowd at {g['venue']} ÷ published capacity)",
                              g["capacity_source"]))
    r.add("Attendance", items)
    r.add("National TV audiences", [Item(f"{x['event']} ({x['network']}): ", f"{_n(x['avg_viewers'])} average viewers ({x['label']})", x["source_url"])
                                    for _, x in pack["tv"].head(3).iterrows()])
    v, items = pack["views"], []
    if v:
        chg = f"; {100 * (v['avg_30'] / v['prev_30'] - 1):+.0f}% on the 30 days before" if v.get("prev_30") else ""
        items.append(Item("Wikipedia page views: ", f"{_n(v['avg_30'])} a day over the 30 days to {v['through']}{chg}; ranked {v['rank']} of {v['of']} teams (Confirmed)",
                          v["source_url"]))
    m = pack["momentum"]
    if m:
        items.append(Item("Fan momentum, next 7 days: ", f"{_n(m['low'])} to {_n(m['high'])} views a day against {_n(m['last'])} last week "
                          f"(ESTIMATE, confidence {m['confidence']}: a model that beat a simple guess in {m['months_won']} of {m['months']} test months)"))
    r.add("Fan interest", items)
    n = pack["news"]
    r.add("News coverage, last 90 days", ([Item("Headlines naming the team: ", f"{n['count']} from {n['outlets']} outlets, {n['business']} of them business stories")]
                                         + [Item(f"{x['date']}: ", x["headline"][:110] + " (" + x["label"] + ")", x["source_url"]) for _, x in n["top"].iterrows()])
          if n and n["count"] else [])
    r.add("Players on record", [Item(f"{x['name']}: ", f"{_n(x['social_followers'])} published followers ({x['label']})", x["source_url"])
                                for _, x in pack["players"].head(4).iterrows()])
    return r
