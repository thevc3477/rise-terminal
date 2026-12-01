"""One-page briefs for a team, an athlete or a city, as Markdown or PDF.

Only data recorded in RISE is used. Each line carries its label and source. Blanks are shown as
'not disclosed' / 'not on record', never filled in. Athlete value is always an ESTIMATE range.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import pandas as pd
from fpdf import FPDF

from .athlete_value import Assumption, estimate_table
from .brief import _short, _t

FOOTER = "For information only. Not financial, investment, or legal advice."
MAX_ITEMS = 5   # per section, to keep the brief to one page


@dataclass
class Item:
    lead: str
    text: str
    source: str | None = None


@dataclass
class Report:
    title: str
    subtitle: str
    sections: list[tuple[str, list[Item], int]] = field(default_factory=list)  # (heading, items, total rows)

    def add(self, heading: str, items: list[Item]):
        self.sections.append((heading, items[:MAX_ITEMS], len(items)))


def _usd(v) -> str:
    return "not disclosed" if v is None or pd.isna(v) else f"${v:,.0f}"


def _s(v, missing="not on record") -> str:
    return missing if v is None or (isinstance(v, float) and pd.isna(v)) or v == "" else str(v)


def team_report(team_id: str, t: dict[str, pd.DataFrame]) -> Report:
    tm = t["teams"][t["teams"]["id"] == team_id].iloc[0]
    r = Report(f"Team brief: {tm['name']}",
               f"{_s(tm['city'])} | {tm['league']} | {tm['status']} | since {_s(None if pd.isna(tm['start_year']) else int(tm['start_year']))}")
    r.add("Team", [Item("Profile: ", f"{tm['name']}, {_s(tm['city'])} ({tm['label']})", tm["source_url"])])
    o = t["owners"][t["owners"]["team_id"] == team_id]
    r.add("Ownership", [Item(f"{x['owner_or_group']}: ", f"{_s(x['role'], 'role not stated')}; {_s(x['stake_note'], 'stake not stated')}"
                             + (f"; other holdings: {x['other_holdings']}" if isinstance(x["other_holdings"], str) else "")
                             + f" ({x['label']})", x["source_url"]) for _, x in o.iterrows()])
    v = t["valuations"][t["valuations"]["team_id"] == team_id].sort_values(["year", "outlet"], ascending=[False, True])
    r.add("Published valuations (outlets differ)", [Item(f"{x['outlet']} {int(x['year'])}: ", f"{_usd(x['value_usd'])} ({x['label']})", x["source_url"])
                                                    for _, x in v.iterrows()])
    d = t["deals"][t["deals"]["team_id"] == team_id].sort_values("start_date", ascending=False)
    r.add("Deals", [Item(f"{x['partner']}: ", f"{x['industry']}, {x['deal_type']}, {_usd(x['value_usd'])}, "
                         f"term {_s(x['term'], 'not stated')} ({x['label']})", x["source_url"]) for _, x in d.iterrows()])
    a = t["arenas"][t["arenas"]["team_id"] == team_id]
    r.add("Arena", [Item(f"{x['arena_name']}: ", f"naming rights {_s(x['naming_rights_partner'])}; owner {_s(x['owner_entity'])} ({x['label']})",
                         x["source_url"]) for _, x in a.iterrows()])
    p = t["athletes"][t["athletes"]["team_id"] == team_id]
    r.add("Athletes on record", [Item(f"{x['name']}: ", f"{_s(x['position'], 'position not stated')}; "
                                      f"{'followers not on record' if pd.isna(x['social_followers']) else f'{int(x.social_followers):,} followers'} ({x['label']})",
                                      x["source_url"]) for _, x in p.iterrows()])
    return r


def athlete_report(athlete_id: str, t: dict[str, pd.DataFrame], assumptions: dict[str, Assumption] | None,
                   value_inputs: pd.DataFrame | None) -> Report:
    a = t["athletes"][t["athletes"]["id"] == athlete_id].iloc[0]
    team = t["teams"][t["teams"]["id"] == a["team_id"]]["name"]
    r = Report(f"Athlete brief: {a['name']}", f"{team.iloc[0] if len(team) else 'no team on record'} | {_s(a['position'], 'position not stated')}")
    sal = "no reported salary on record" if pd.isna(a["salary_usd"]) else f"reported salary {_usd(a['salary_usd'])}"
    fol = "followers not on record" if pd.isna(a["social_followers"]) else f"{int(a['social_followers']):,} social followers"
    r.add("Profile", [Item("On record: ", f"{sal}; {fol} ({a['label']})", a["source_url"])])
    if assumptions is not None and value_inputs is not None and not value_inputs.empty:
        vi = value_inputs[value_inputs["athlete_id"] == athlete_id]
        if not vi.empty:
            e = estimate_table(vi, assumptions).iloc[0]
            if e["methods_used"]:
                items = [Item("Wide range: ", f"{_usd(e['wide_low'])} to {_usd(e['wide_high'])} (ESTIMATE, {int(e['methods_used'])} method(s))"),
                         Item("Core range: ", f"{_usd(e['core_low'])} to {_usd(e['core_high'])} (ESTIMATE)"),
                         Item("Inputs: ", f"{int(e['deal_count'])} deal(s); followers {_s(None if pd.isna(e['social_followers']) else f'{int(e.social_followers):,}')}; "
                                          f"avg daily pageviews {_s(None if pd.isna(e['avg_daily_pageviews']) else f'{e.avg_daily_pageviews:,.0f}')}; "
                                          f"{int(e['cited_value_count'])} cited media value(s)")]
                if e["uses_placeholder"]:
                    items.append(Item("Caution: ", "uses PLACEHOLDER multipliers that have not been researched"))
                r.add("Annual commercial value: ESTIMATE range (never a single number)", items)
    d = t["athlete_deals"][t["athlete_deals"]["athlete_id"] == athlete_id].sort_values("start_date", ascending=False)
    r.add("Brand deals", [Item(f"{x['brand']}: ", f"{x['industry']}, {x['deal_type']}, {_usd(x['value_usd'])} ({x['label']})", x["source_url"])
                          for _, x in d.iterrows()])
    c = t["athlete_cited_values"][t["athlete_cited_values"]["athlete_id"] == athlete_id]
    r.add("Values cited by media", [Item(f"{x['outlet']}: ", f"{x['metric']} {_usd(x['value_usd'])} ({x['label']})", x["source_url"]) for _, x in c.iterrows()])
    ties = t["athlete_city_ties"][t["athlete_city_ties"]["athlete_id"] == athlete_id]
    r.add("City ties", [Item(f"{x['city']}: ", f"{x['tie_type']} ({x['label']})", x["source_url"]) for _, x in ties.iterrows()])
    return r


def city_report(city: str, t: dict[str, pd.DataFrame]) -> Report:
    def same(df):
        return df[df["city"].str.strip().str.lower() == city.lower()] if not df.empty else df
    r = Report(f"City brief: {city}", "Teams, expansion, athletes with ties, local partners and events on record")
    r.add("Teams", [Item(f"{x['name']}: ", f"{x['league']}, {x['status']} ({x['label']})", x["source_url"]) for _, x in same(t["teams"]).iterrows()])
    r.add("Expansion", [Item(f"{x['league']} ({x['status']}): ", f"fee {_usd(x['expansion_fee_usd'])}; target season "
                             f"{'not announced' if pd.isna(x['target_season']) else int(x['target_season'])}; "
                             f"group {_s(x['ownership_group'])} ({x['label']})", x["source_url"]) for _, x in same(t["expansion"]).iterrows()])
    ties = same(t["athlete_city_ties"])
    names = t["athletes"].set_index("id")["name"] if not t["athletes"].empty else pd.Series(dtype=str)
    r.add("Athletes with ties", [Item(f"{names.get(x['athlete_id'], x['athlete_id'])}: ", f"{x['tie_type']} ({x['label']})", x["source_url"])
                                 for _, x in ties.iterrows()])
    r.add("Local partners", [Item(f"{x['name']} [{x['type']}]: ", f"{_s(x['focus_area'], 'focus not stated')} ({x['label']})"
                                  + (f" | website: {_short(x['contact_url'], 40)}" if isinstance(x["contact_url"], str) else ""),
                                  x["source_url"]) for _, x in same(t["local_partners"]).iterrows()])
    ev = same(t["events"])
    r.add("Events", [Item(f"{x['name']}: ", f"{x['date']}, {x['type']}, venue {_s(x['venue'], 'not announced')} ({x['label']})", x["source_url"])
                     for _, x in (ev.sort_values("date") if not ev.empty else ev).iterrows()])
    return r


# ---------------------------------------------------------------- rendering
def to_markdown(r: Report) -> str:
    L = [f"# {r.title}", f"{r.subtitle} · Prepared {date.today().isoformat()}", ""]
    for heading, items, total in r.sections:
        L.append(f"## {heading}")
        if not items:
            L.append("_Nothing on record._")
        for it in items:
            L.append(f"- **{it.lead}**{it.text}" + (f" [source]({it.source})" if it.source else ""))
        if total > len(items):
            L.append(f"- _+{total - len(items)} more in RISE_")
        L.append("")
    L += ["---", f"_{FOOTER} Data entered by hand from public sources; labels show how solid each item is._"]
    return "\n".join(L) + "\n"


def to_pdf(r: Report) -> bytes:
    pdf = FPDF(orientation="P", unit="mm", format="Letter")
    pdf.set_auto_page_break(False)
    pdf.set_margins(14, 12, 14)
    pdf.add_page()
    W = pdf.w - 28
    pdf.set_text_color(20, 33, 61)
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(W, 8, _t("RISE " + r.title), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    pdf.cell(W, 5, _t(f"{r.subtitle}  |  Prepared: {date.today().isoformat()}"), new_x="LMARGIN", new_y="NEXT")
    for heading, items, total in r.sections:
        pdf.ln(2.2)
        pdf.set_font("Helvetica", "B", 10)
        pdf.set_text_color(200, 85, 61)
        pdf.cell(W, 5.5, _t(heading), new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(20, 33, 61)
        pdf.set_font("Helvetica", "", 8)
        if not items:
            pdf.multi_cell(W, 4, "Nothing on record.", align="L", new_x="LMARGIN", new_y="NEXT")
        for it in items:
            pdf.set_font("Helvetica", "", 8)
            pdf.multi_cell(W, 4, f"**{_t(it.lead).replace('**', '')}**{_t(it.text).replace('**', '')}", markdown=True,
                           align="L", new_x="LMARGIN", new_y="NEXT")
            if it.source:
                pdf.set_font("Helvetica", "I", 7)
                pdf.set_text_color(92, 99, 120)
                pdf.multi_cell(W, 3.4, _t("Source: " + _short(it.source, 95)), align="L", new_x="LMARGIN", new_y="NEXT")
                pdf.set_text_color(20, 33, 61)
        if total > len(items):
            pdf.set_font("Helvetica", "I", 7.5)
            pdf.multi_cell(W, 4, f"+{total - len(items)} more in RISE", align="L", new_x="LMARGIN", new_y="NEXT")
    if pdf.get_y() > pdf.h - 16:
        raise ValueError("Brief does not fit on one page.")
    pdf.set_y(pdf.h - 13)
    pdf.set_font("Helvetica", "I", 7.5)
    pdf.set_text_color(92, 99, 120)
    pdf.multi_cell(W, 3.6, _t(FOOTER + " Data entered by hand from public sources; labels show how solid each item is."), align="L")
    return bytes(pdf.output())
