"""Ask RISE: answer plain-English questions ONLY from the RISE database, with sources.

How it works today (no AI): it looks for names it knows (teams, athletes, owners, cities, industries)
and topic words (owner, deal, valuation, arena, expansion, news, salary, followers, events, partners),
then returns the matching rows. If nothing matches, it says so. It never answers from outside knowledge.

LLM plug-in (later): set RISE_LLM_API_KEY and fill in `llm_phrase()` below. The model must only be given
the rows this module already found, and must be told to answer from those rows alone and cite them.
The rows and source links shown to the user always come from the database, not from the model.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

import pandas as pd

from .athlete_value import Assumption, estimate_table
from .tables import INDUSTRIES

NO_ANSWER = "I can't answer that from the RISE database. Try naming a team, athlete, owner, city or industry."

INTENTS: dict[str, tuple[str, ...]] = {
    "owners": ("own", "investor", "stake", "holding"),
    "deals": ("deal", "sponsor", "partner", "endorse", "brand"),
    "valuation": ("valuation", "valued", "worth", "value"),
    "arena": ("arena", "naming rights", "venue", "where do", "where does"),
    "expansion": ("expansion", "expand", "new team", "new city"),
    "news": ("news", "latest", "headline", "happened", "recent"),
    "salary": ("salary", "paid", "earn", "make"),
    "followers": ("follower", "social", "audience"),
    "events": ("event", "festival", "all-star", "game"),
    "local": ("nonprofit", "local partner", "community", "women-owned", "creator", "dj"),
}


@dataclass
class Answer:
    text: str
    sections: list[tuple[str, pd.DataFrame]] = field(default_factory=list)
    understood: dict = field(default_factory=dict)
    used_llm: bool = False


def llm_phrase(question: str, facts: list[str], api_key: str) -> str | None:
    """STUB: plug an LLM in here later to turn `facts` into a friendlier sentence.

    Rules for whoever implements this:
      - Send ONLY `question` and `facts` (strings built from database rows). No outside lookups.
      - Instruct the model: "Answer using only these facts. If they don't answer the question, say so."
      - Return None on any error so RISE falls back to the plain answer.
    """
    return None


def _has(q: str, name) -> bool:
    return isinstance(name, str) and len(name) >= 3 and re.search(r"\b" + re.escape(name.lower()) + r"\b", q) is not None


def _find(q: str, names) -> list[str]:
    """Names mentioned in the question. Matches the full name, or its last word if 4+ letters (e.g. a nickname)."""
    found = []
    for n in dict.fromkeys(x for x in names if isinstance(x, str) and x.strip()):
        last = n.split()[-1]
        if _has(q, n) or (len(last) >= 4 and len(n.split()) > 1 and _has(q, last)):
            found.append(n)
    return found


def _usd(v) -> str:
    return "not disclosed" if v is None or pd.isna(v) else f"${v:,.0f}"


def answer(question: str, t: dict[str, pd.DataFrame], assumptions: dict[str, Assumption] | None = None,
           value_inputs: pd.DataFrame | None = None) -> Answer:
    q = " " + (question or "").lower().strip() + " "
    if not q.strip():
        return Answer("Type a question, for example: Who owns the Example City Comets?")

    teams_ = _find(q, t["teams"]["name"]) if not t["teams"].empty else []
    athletes_ = _find(q, t["athletes"]["name"]) if not t["athletes"].empty else []
    owners_ = [o for o in dict.fromkeys(t["owners"]["owner_or_group"]) if _has(q, o)] if not t["owners"].empty else []
    city_pool = set()
    for n in ("teams", "expansion", "events", "local_partners", "athlete_city_ties"):
        if not t[n].empty:
            city_pool |= set(t[n]["city"].dropna())
    cities_ = [c for c in sorted(city_pool) if _has(q, c) and not any(c.lower() in tm.lower() for tm in teams_)]
    industries_ = [i for i in INDUSTRIES if i != "other" and _has(q, i)]
    intents = [k for k, words in INTENTS.items() if any(w in q for w in words)]
    understood = {"teams": teams_, "athletes": athletes_, "owners": owners_, "cities": cities_,
                  "industries": industries_, "topics": intents}

    S: list[tuple[str, pd.DataFrame]] = []
    facts: list[str] = []

    def add(title: str, df: pd.DataFrame, fact: str | None = None):
        if df is not None and not df.empty:
            S.append((title, df))
            facts.append(fact or f"{title}: {len(df)} row(s).")

    def want(*names) -> bool:
        return not intents or any(n in intents for n in names)

    for name in teams_:
        tid = t["teams"][t["teams"]["name"] == name].iloc[0]["id"]
        if want("owners"):
            o = t["owners"][t["owners"]["team_id"] == tid]
            add(f"Owners of {name}", o, f"{name} owners on record: " + "; ".join(
                f"{r['owner_or_group']} ({r['role'] or 'role not stated'}, {r['label']})" for _, r in o.iterrows()))
        if want("deals"):
            d = t["deals"][t["deals"]["team_id"] == tid]
            add(f"Deals for {name}", d, f"{name} has {len(d)} deal(s) on record: " + "; ".join(
                f"{r['partner']} ({r['industry']}, {r['deal_type']}, {_usd(r['value_usd'])}, {r['label']})" for _, r in d.iterrows()))
        if want("valuation"):
            v = t["valuations"][t["valuations"]["team_id"] == tid].sort_values(["year", "outlet"], ascending=[False, True])
            add(f"Published valuations of {name}", v, f"Published valuations of {name} (outlets differ; not RISE's view): " + "; ".join(
                f"{r['outlet']} {int(r['year'])}: {_usd(r['value_usd'])} ({r['label']})" for _, r in v.iterrows()))
        if want("arena"):
            a = t["arenas"][t["arenas"]["team_id"] == tid]
            add(f"Arena for {name}", a, f"{name} arena on record: " + "; ".join(
                f"{r['arena_name']} ({r['label']})" for _, r in a.iterrows()))
        if want("news"):
            n = t["news_items"][t["news_items"]["entity"] == name] if not t["news_items"].empty else t["news_items"]
            add(f"News about {name}", n.sort_values("date", ascending=False) if not n.empty else n)

    for name in athletes_:
        arow = t["athletes"][t["athletes"]["name"] == name].iloc[0]
        aid = arow["id"]
        if want("deals"):
            d = t["athlete_deals"][t["athlete_deals"]["athlete_id"] == aid]
            add(f"Deals for {name}", d, f"{name} has {len(d)} brand deal(s) on record: " + "; ".join(
                f"{r['brand']} ({r['industry']}, {_usd(r['value_usd'])}, {r['label']})" for _, r in d.iterrows()))
        if want("valuation") and assumptions is not None and value_inputs is not None and not value_inputs.empty:
            vi = value_inputs[value_inputs["athlete_id"] == aid]
            if not vi.empty:
                est = estimate_table(vi, assumptions)
                e = est.iloc[0]
                if e["methods_used"]:
                    cols = ["athlete", "label", "methods_used", "wide_low", "wide_high", "core_low", "core_high",
                            "deal_count", "social_followers", "avg_daily_pageviews", "cited_value_min_usd", "cited_value_max_usd"]
                    S.append((f"Athlete value ESTIMATE range for {name} (never a single number)", est[cols]))
                    facts.append(f"RISE does not give a single worth for {name}. ESTIMATE range from {int(e['methods_used'])} "
                                 f"method(s): wide {_usd(e['wide_low'])} to {_usd(e['wide_high'])}, core {_usd(e['core_low'])} "
                                 f"to {_usd(e['core_high'])}" + (" (uses placeholder multipliers)." if e["uses_placeholder"] else "."))
            c = t["athlete_cited_values"][t["athlete_cited_values"]["athlete_id"] == aid]
            add(f"Values media outlets cited for {name}", c)
        if "salary" in intents or "followers" in intents or not intents:
            sal = "no reported salary on record" if pd.isna(arow["salary_usd"]) else f"reported salary {_usd(arow['salary_usd'])}"
            fol = "no follower count on record" if pd.isna(arow["social_followers"]) else f"{int(arow['social_followers']):,} social followers"
            add(f"Profile of {name}", t["athletes"][t["athletes"]["id"] == aid], f"{name}: {sal}; {fol} ({arow['label']}).")
        if want("news"):
            n = t["news_items"][t["news_items"]["entity"] == name] if not t["news_items"].empty else t["news_items"]
            add(f"News about {name}", n)

    for name in owners_:
        o = t["owners"][t["owners"]["owner_or_group"] == name].merge(
            t["teams"][["id", "name"]].rename(columns={"id": "team_id", "name": "team"}), on="team_id", how="left")
        add(f"Holdings of {name}", o, f"{name} is on record with: " + "; ".join(
            f"{r['team']} ({r['role'] or 'role not stated'}, {r['label']})" for _, r in o.iterrows())
            + "".join(f"; other holdings: {h}" for h in dict.fromkeys(o["other_holdings"].dropna())))

    for c in cities_:
        same = lambda df: df[df["city"].str.strip().str.lower() == c.lower()] if not df.empty else df  # noqa: E731
        if want("expansion"):
            x = same(t["expansion"])
            add(f"Expansion status for {c}", x, f"Expansion in {c}: " + "; ".join(
                f"{r['league']} {r['status']}, fee {_usd(r['expansion_fee_usd'])}, target season "
                f"{'not announced' if pd.isna(r['target_season']) else int(r['target_season'])} ({r['label']})" for _, r in x.iterrows()))
        if want("events"):
            add(f"Events in {c}", same(t["events"]))
        if want("local"):
            add(f"Local partners in {c}", same(t["local_partners"]))
        if not intents:
            add(f"Teams based in {c}", same(t["teams"]))

    for ind in industries_:
        d = t["deals"][t["deals"]["industry"] == ind] if not t["deals"].empty else t["deals"]
        ad = t["athlete_deals"][t["athlete_deals"]["industry"] == ind] if not t["athlete_deals"].empty else t["athlete_deals"]
        tot = pd.concat([d["value_usd"], ad["value_usd"]]).dropna()
        fact = (f"{ind}: {len(d)} team/league deal(s) and {len(ad)} athlete deal(s) on record; disclosed total "
                f"{_usd(tot.sum()) if len(tot) else 'none disclosed'} across {len(tot)} deal(s) with a cited value.")
        if not d.empty:
            add(f"Team and league deals in {ind}", d, fact)
            fact = None
        if not ad.empty:
            add(f"Athlete deals in {ind}", ad, fact)

    if not (teams_ or athletes_ or owners_ or cities_ or industries_):
        if "expansion" in intents:
            add("All expansion rows", t["expansion"])
        if "news" in intents and not t["news_items"].empty:
            add("Latest news", t["news_items"].sort_values("date", ascending=False).head(10))
        if "valuation" in intents:
            add("All published team valuations", t["valuations"])
        if "owners" in intents:
            add("All owners", t["owners"])
        if "events" in intents:
            add("All events", t["events"])

    if not S:
        return Answer(NO_ANSWER, understood=understood)
    text = "\n".join(f"- {f}" for f in facts)
    used = False
    key = os.environ.get("RISE_LLM_API_KEY")
    if key:
        phrased = llm_phrase(question, facts, key)
        if phrased:
            text, used = phrased, True
    return Answer(text, S, understood, used)
