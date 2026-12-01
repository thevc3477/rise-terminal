"""Export an activation plan as a Markdown brief or a one-page PDF."""

from __future__ import annotations

from datetime import date

from fpdf import FPDF

from .planner import Plan

DISCLAIMER = ("For information only. Not financial, investment, or legal advice. Suggestions come only from data "
              "recorded in RISE (public sources). Relevance ranking, not a valuation. Blanks (____) are for you to fill in.")
TOP_ATHLETES, TOP_PARTNERS, TOP_EVENTS = 5, 6, 3


def _event_line(plan: Plan) -> str:
    if not plan.event:
        return "none selected"
    e = plan.event
    return f"{e.get('name')} ({e.get('date')}, {e.get('type')})"


def to_markdown(plan: Plan) -> str:
    L = [f"# Activation brief: {plan.city}",
         f"**Goal:** {plan.goal} · **Industry:** {plan.industry} · **Event:** {_event_line(plan)} · "
         f"**Prepared:** {date.today().isoformat()}", "", f"_{DISCLAIMER}_", ""]
    L.append("## Athletes (city ties + industry fit)")
    if plan.athletes.empty:
        L.append("_None recorded._")
    for _, a in plan.athletes.head(TOP_ATHLETES).iterrows():
        src = " ".join(f"[source]({u})" for u in str(a["sources"]).split())
        L.append(f"- **{a['athlete']}**: {a['why']} ({a['labels']}) {src}")
    L += ["", "## Local partners"]
    if plan.partners.empty:
        L.append("_None recorded._")
    for _, p in plan.partners.head(TOP_PARTNERS).iterrows():
        site = f" · [website]({p['contact_url']})" if isinstance(p["contact_url"], str) and p["contact_url"] else ""
        L.append(f"- **{p['name']}** ({p['type']}): {p['why']} ({p['label']}) [source]({p['source_url']}){site}")
    L += ["", "## Events"]
    if plan.events.empty:
        L.append("_None recorded._")
    for _, e in plan.events.head(TOP_EVENTS).iterrows():
        venue = f" at {e['venue']}" if isinstance(e["venue"], str) and e["venue"] else ""
        L.append(f"- **{e['name']}**, {e['date']}{venue} ({e['type']}): {e['why']} ({e['label']}) [source]({e['source_url']})")
    L += ["", "## Measurement checklist", "", "| Goal | Metric | How to track | Renew / drop rule |", "|---|---|---|---|"]
    for _, c in plan.checklist.iterrows():
        L.append(f"| {c['goal']} | {c['metric']} | {c['how_to_track']} | {c['renew_drop_rule']} |")
    if plan.notes:
        L += ["", "## Gaps in our data"] + [f"- {n}" for n in plan.notes]
    return "\n".join(L) + "\n"


# ---------------------------------------------------------------- PDF (one page)
_REPL = {"≥": ">=", "≤": "<=", "–": "-", "—": "-", "’": "'", "‘": "'", "“": '"', "”": '"', "…": "..."}


def _t(s) -> str:
    s = "" if s is None else str(s)
    for k, v in _REPL.items():
        s = s.replace(k, v)
    return s.encode("latin-1", "replace").decode("latin-1")


def _short(url: str, n: int = 60) -> str:
    u = (url or "").replace("https://", "").replace("http://", "")
    return u if len(u) <= n else u[: n - 3] + "..."


class _PDF(FPDF):
    pass


def to_pdf(plan: Plan) -> bytes:
    pdf = _PDF(orientation="P", unit="mm", format="Letter")
    pdf.set_auto_page_break(False)
    pdf.set_margins(14, 12, 14)
    pdf.add_page()
    W = pdf.w - 28

    def h(text, size=10, top=2.5):
        pdf.ln(top)
        pdf.set_font("Helvetica", "B", size)
        pdf.set_text_color(200, 85, 61)
        pdf.cell(W, 5.5, _t(text), new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(20, 33, 61)

    def line(text, size=8, bold_prefix=""):
        pdf.set_font("Helvetica", "", size)
        body = _t(text).replace("**", "")
        if bold_prefix:
            body = f"**{_t(bold_prefix).replace('**', '')}**{body}"
        pdf.multi_cell(W, 4, body, markdown=True, align="L", new_x="LMARGIN", new_y="NEXT")

    def src(text, size=7):
        pdf.set_font("Helvetica", "I", size)
        pdf.set_text_color(92, 99, 120)
        pdf.multi_cell(W, 3.4, _t(text), align="L", new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(20, 33, 61)

    pdf.set_text_color(20, 33, 61)
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(W, 8, _t(f"RISE activation brief: {plan.city}"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    pdf.cell(W, 5, _t(f"Goal: {plan.goal}  |  Industry: {plan.industry}  |  Event: {_event_line(plan)}  |  "
                      f"Prepared: {date.today().isoformat()}"), new_x="LMARGIN", new_y="NEXT")
    src(DISCLAIMER)

    h("Athletes (city ties + industry fit)")
    if plan.athletes.empty:
        line("None recorded.")
    for _, a in plan.athletes.head(TOP_ATHLETES).iterrows():
        line(f"{a['why']} ({a['labels']})", bold_prefix=f"{a['athlete']}: ")
        src("Source: " + " | ".join(_short(u) for u in str(a["sources"]).split()[:2]))

    h("Local partners")
    if plan.partners.empty:
        line("None recorded.")
    for _, p in plan.partners.head(TOP_PARTNERS).iterrows():
        site = f" | website: {_short(p['contact_url'], 40)}" if isinstance(p["contact_url"], str) and p["contact_url"] else ""
        line(f"{p['why']} ({p['label']})", bold_prefix=f"{p['name']} [{p['type']}]: ")
        src(f"Source: {_short(p['source_url'])}{site}")

    h("Events")
    if plan.events.empty:
        line("None recorded.")
    for _, e in plan.events.head(TOP_EVENTS).iterrows():
        venue = f" at {e['venue']}" if isinstance(e["venue"], str) and e["venue"] else ""
        line(f"{e['date']}{venue} ({e['type']}): {e['why']} ({e['label']})", bold_prefix=f"{e['name']}: ")
        src(f"Source: {_short(e['source_url'])}")

    h("Measurement checklist")
    widths = [W * 0.2, W * 0.32, W * 0.48]
    pdf.set_font("Helvetica", "B", 7.5)
    for wd, head in zip(widths, ["Metric", "How to track", "Renew / drop rule"]):
        pdf.cell(wd, 5, head, border="B")
    pdf.ln(5)
    pdf.set_font("Helvetica", "", 7.2)
    for _, c in plan.checklist.iterrows():
        y0 = pdf.get_y()
        x0 = pdf.l_margin
        heights = []
        for i, (wd, txt) in enumerate(zip(widths, [c["metric"], c["how_to_track"], c["renew_drop_rule"]])):
            pdf.set_xy(x0 + sum(widths[:i]), y0)
            pdf.multi_cell(wd - 1.5, 3.6, _t(txt), align="L")
            heights.append(pdf.get_y() - y0)
        pdf.set_xy(x0, y0 + max(heights) + 0.8)

    if plan.notes:
        h("Gaps in our data", size=9)
        for n in plan.notes:
            line("- " + n, size=7.5)

    if pdf.get_y() > pdf.h - 10:
        raise ValueError("Brief does not fit on one page; reduce the number of items.")
    return bytes(pdf.output())
