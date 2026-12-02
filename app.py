"""RISE terminal: WNBA business data prototype (internal, non-public).

Run:  streamlit run app.py
"""

from __future__ import annotations

import re
import sqlite3
import os
import sys
from datetime import date, timedelta
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

import csv

from rise.load import DATA_DIR, DB_PATH, REJECTS_PATH, db_is_stale, load_all, missing_from_db
from rise.updater import install_update, plan_update
from rise.validate import validate_row
from rise.ask import answer as ask_rise
from rise.athlete_value import ASSUMPTIONS_PATH, Assumption, estimate_table, estimate_trend, load_assumptions
from rise.brandfit import GOAL_WEIGHTS, rank_athletes, rank_events, rank_teams
from rise.brief import to_markdown, to_pdf
from rise.changes import changed_since, watch_hits
from rise.newsintel import GROUPS as TAPE_GROUPS, TAGS as TAPE_TAGS, Names as TapeNames, enrich as enrich_news, money_moves, _usd as tape_usd
from rise.sources import tier as source_tier
from rise.whitespace import (CAVEAT as WS_CAVEAT, category_summary as ws_category_summary, coverage as ws_coverage,
                             league_partners as ws_league_partners, team_grid as ws_team_grid, team_view as ws_team_view)
from rise.renewal import renewal_pack, to_report as renewal_to_report
from rise.trust import facts as trust_facts, summary as trust_summary
from rise.finance import METHOD as MULT_METHOD, deal_multiple, multiples as revenue_multiples
import html as _html
import hashlib
import json
from urllib.parse import urlparse

from rise.news import (build_matcher, categorize, fetch_news, is_stale as news_is_stale, last_fetch as news_last_fetch, load_feeds, mark_fetched,
                       start_background_fetch as start_news_fetch, take_news_ready as news_ready)
from rise.ownermap import build_edges, connectors, to_dot
from rise.xfeed import (fetch_x_posts, forget_token as x_forget, load_accounts as load_x_accounts,
                        save_token as x_save, token as x_token)
from rise.markets import market
from rise.geo import locate as locate_city
from urllib.parse import urlparse
from rise.brand import avatar, badge, brand_logo, image_page, style_for
from rise.sponsors import INDICATORS as SPONSOR_INDICATORS, MAX_SCORE as SPONSOR_MAX, find_sponsors, reason as sponsor_reason
from rise.pageviews import (load_titles as load_wiki_titles, save_contact as save_wiki_contact,
                            fetch_images_in_browser, start_background_update as start_views_update, start_images_update,
                            take_ready_flag as views_ready, update_pageviews)
from rise.planner import GOALS, build_plan
from rise import reports
from rise.pricing import combined_deals, find_comparables, position, range_summary
from rise.tables import EXPANSION_STATUSES, INDUSTRIES, LABELS, NEWS_CATEGORIES, TABLES, load_order

LABEL_BADGE = {"Confirmed": "✅ Confirmed", "Reported": "📰 Reported", "Rumor": "💬 Rumor", "ESTIMATE": "⚠️ ESTIMATE"}


def label_tier(r) -> str:
    """Confidence label plus the kind of source behind it: Official (press release, filing, government), News, Research or Reference."""
    lab = LABEL_BADGE.get(r["label"], r["label"])
    u = r.get("source_url")
    return f"{lab} · {source_tier(u)}" if isinstance(u, str) and u.startswith("http") else lab
DISCLAIMER = ("Internal prototype. For information only. Not financial, investment, or legal advice. "
              "Every number links to its source; labels show how solid it is.")

# True when RISE runs inside a web page (the shared demo link) instead of on a computer.
IS_WEB = sys.platform == "emscripten" or os.environ.get("RISE_WEB") == "1"
# ---- the public web page: a short, view-only snapshot. Updated by hand for now; a daily push will set this date later.
WEB_LAST_UPDATED = "Dec 2, 2026"
WEB_LIMITED = False      # True would cut the public page down to five summary pages and hold back the rows in WEB_HOLD
# Rows held back from the public page until someone has checked them. They stay in RISE itself, labeled as they are.
WEB_HOLD = {"deals": {"D-T-CHI-04", "D-T-CHI-05", "D-T-CHI-06", "D-T-CHI-08", "D-T-CHI-09"}, "transactions": {"TX-CHI-2023-1"}}

st.set_page_config(page_title="RISE", layout="wide", initial_sidebar_state="collapsed")


# ---------------------------------------------------------------- compatibility with older Streamlit
# Older Streamlit versions (e.g. the one Python 3.9 gets) use use_container_width instead of width=.
def _accept_width(name: str) -> None:
    import inspect

    from streamlit.delta_generator import DeltaGenerator

    orig = getattr(DeltaGenerator, name, None)
    if orig is None or "width" in inspect.signature(orig).parameters:
        return

    def wrapper(self, *args, width=None, **kwargs):
        if width is not None:
            kwargs["use_container_width"] = width == "stretch"
        return orig(self, *args, **kwargs)

    setattr(DeltaGenerator, name, wrapper)
    main = getattr(st, "_main", None)
    if main is not None:
        setattr(st, name, getattr(main, name))


for _name in ("altair_chart", "graphviz_chart", "dataframe", "data_editor", "button", "download_button"):
    _accept_width(_name)


# ---------------------------------------------------------------- data access
def ensure_db() -> None:
    """Rebuild the app's database whenever it is missing, incomplete, or older than the data files or the schema.
    This is what keeps the app in step after an update or the daily refresh, with no manual reload."""
    if db_is_stale():
        load_all()
        read_table.clear()
        gaps = missing_from_db()
        if gaps:
            st.error("RISE could not build its database. Missing: " + ", ".join(gaps[:8])
                     + ". Run: python scripts/load_data.py and send the output.")
            st.stop()


@st.cache_data(show_spinner=False, max_entries=120)
def read_table(name: str, mtime: float) -> pd.DataFrame:
    # mtime is part of the cache key on purpose: the moment the database file is rebuilt (new headlines, a data update,
    # the daily refresh), every page reads the new rows. No restart and no manual reload.
    with sqlite3.connect(DB_PATH) as conn:
        return pd.read_sql_query(f"SELECT * FROM {name}", conn)


def db_mtime() -> float:
    return Path(DB_PATH).stat().st_mtime if Path(DB_PATH).exists() else 0.0


def all_tables() -> dict[str, pd.DataFrame]:
    """Every table, with cities shown under one market name (Brooklyn -> New York, Arlington Wings -> Dallas).

    The CSV rows are untouched; teams keep their exact published location in a 'location' column.
    """
    m = db_mtime()
    out = {n: read_table(n, m).copy() for n in TABLES}
    t = out["teams"]
    if not t.empty:
        t.insert(t.columns.get_loc("city") + 1, "location", t["city"])
        t["city"] = t["city"].map(lambda c: market(c, team=True))
    ties = out["athlete_city_ties"]
    if not ties.empty:
        is_team = ties["tie_type"].isin(["current team", "past team"])
        ties["city"] = [market(c, team=bool(tm)) for c, tm in zip(ties["city"], is_team)]
    for n in ("local_partners", "events"):
        if not out[n].empty:
            out[n]["city"] = out[n]["city"].map(market)
    # an athlete with no follower figure on her own row uses the latest published platform figure (Instagram first)
    ath, fi = out["athletes"], out["fan_interest"]
    if not ath.empty:
        ath["followers_from"] = ath["social_followers"].map(lambda v: None if pd.isna(v) else "as cited")
        if not fi.empty:
            soc = fi[fi["metric"].isin(["instagram_followers", "total_followers", "tiktok_followers", "x_followers"])].sort_values("date")
            latest = soc.groupby(["entity", "metric"]).tail(1)
            names = {"instagram_followers": "Instagram", "total_followers": "all platforms", "tiktok_followers": "TikTok", "x_followers": "X"}
            for metric in ("instagram_followers", "total_followers", "tiktok_followers", "x_followers"):
                m = latest[latest["metric"] == metric].set_index("entity")["value"]
                need = ath["social_followers"].isna() & ath["name"].isin(m.index)
                ath.loc[need, "followers_from"] = names[metric]
                ath.loc[need, "social_followers"] = ath.loc[need, "name"].map(m)
    return out


# ---------------------------------------------------------------- display helpers
# Newer Streamlit can show "$5,000,000"; older versions fall back to the built-in dollar style.
_ST_VERSION = tuple(int(x) for x in st.__version__.split(".")[:2])
USD_FORMAT = "$%,.0f" if _ST_VERSION >= (1, 60) else "dollar"


TECH_COLUMNS = ("id", "team_id", "athlete_id", "deal_id", "as_of_date", "source_date")
NICE_NAMES = {"value_usd": "Value", "gap_usd": "Sportico − Forbes", "gap_pct_of_lower": "Gap vs. lower value",
              "disclosed_spend_usd": "Disclosed spending", "disclosed_deal_total_usd": "Disclosed deal total",
              "avg_daily_pageviews": "Avg daily pageviews", "city_pts": "City points", "industry_pts": "Industry points",
              "reach_pts": "Reach points", "goal_fit_pts": "Goal fit points", "upcoming_pts": "Upcoming points",
              "how_to_track": "How to track", "renew_drop_rule": "Renew / drop rule", "source_url": "Source", "url": "Link", "official_site": "Website",
              "contact_url": "Website", "owner_or_group": "Owner or group", "salary_usd": "Reported salary",
              "expansion_fee_usd": "Expansion fee", "naming_rights_partner": "Naming partner",
              "owner_entity": "Building owner", "stake_note": "Stake", "other_holdings": "Other holdings",
              "social_followers": "Followers", "deal_type": "Deal type", "tie_type": "Tie",
              "focus_area": "Focus", "renew_decision": "Renew decision", "start_date": "Start",
              "target_season": "Target season", "announced_date": "Announced", "start_year": "Since"}


def nice(col: str) -> str:
    return NICE_NAMES.get(col, col.replace("_usd", "").replace("_", " ").capitalize())


def _pretty_tables() -> None:
    """Give every table plain column names (e.g. 'wide_low' -> 'Wide low'), unless a name was set already."""
    from streamlit.delta_generator import DeltaGenerator

    orig = DeltaGenerator.dataframe
    if getattr(orig, "_rise_pretty", False):
        return

    def wrapper(self, data=None, *args, column_config=None, **kwargs):
        frame = data if isinstance(data, pd.DataFrame) else getattr(data, "data", None)
        if isinstance(frame, pd.DataFrame):
            cc = dict(column_config or {})
            for c in frame.columns:
                cur = cc.get(c)
                if cur is None:
                    cc[c] = nice(str(c))
                elif isinstance(cur, dict) and not cur.get("label"):
                    cur = dict(cur)
                    cur["label"] = nice(str(c))
                    cc[c] = cur
            column_config = cc
        return orig(self, data, *args, column_config=column_config, **kwargs)

    wrapper._rise_pretty = True
    DeltaGenerator.dataframe = wrapper
    main = getattr(st, "_main", None)
    if main is not None:
        st.dataframe = main.dataframe


_pretty_tables()


def tidy_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Clean view: hide technical columns and end each row with label, source and note."""
    if st.session_state.get("show_all_columns"):
        front = [c for c in ("id", "label", "source_url") if c in df]
        return df[front + [c for c in df.columns if c not in front]]
    tail = [c for c in ("label", "source_url", "note") if c in df]
    keep = [c for c in df.columns if c not in TECH_COLUMNS and c not in tail and not c.startswith("_")]
    return df[keep + tail]


def front_columns(df: pd.DataFrame) -> pd.DataFrame:
    return tidy_columns(df)


def column_config(df: pd.DataFrame) -> dict:
    cfg = {}
    for c in df.columns:
        if c in ("source_url",):
            cfg[c] = st.column_config.LinkColumn(nice(c), display_text="open", width="small")
        elif c in ("url", "official_site", "contact_url"):
            cfg[c] = st.column_config.LinkColumn(nice(c))
        elif c.endswith("_usd"):
            cfg[c] = st.column_config.Column(nice(c), width="medium",
                                             help="Blank = not disclosed. RISE never fills in missing values.")
        elif c.endswith("_date") or c == "date":
            cfg[c] = st.column_config.Column(nice(c), width="medium")
        elif c == "note":
            cfg[c] = st.column_config.TextColumn(nice(c), width="medium")
        else:
            cfg[c] = st.column_config.Column(nice(c))
    return cfg


CAP_COLUMNS = ("industry", "category", "status", "type", "tie_type", "focus_area", "metric", "deal_type", "role", "scope")


def cap(v):
    """First letter in capitals ('food & beverage' -> 'Food & beverage'). Display only; the data is untouched."""
    return v[:1].upper() + v[1:] if isinstance(v, str) and v else v


TITLE_COLS = ("name", "athlete", "headline", "partner", "brand", "owner_or_group", "arena_name", "campaign", "city",
              "team", "entity", "table", "url", "publisher")
SUB_COLS = ("team", "athlete", "league", "outlet", "counterparty", "publisher", "city", "venue", "arena_name")
PILL_COLS = ("industry", "deal_type", "type", "category", "status", "tie_type", "kind", "platform", "metric", "position",
             "role", "scope", "deal_kind", "entity_type")
SKIP_COLS = ("label", "source_url", "note", "sources", "summary", "why", "what_they_did", "result_text")


def _money(v) -> str:
    v = float(v)
    for size, unit in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(v) >= size:
            return f"${v / size:,.1f}".rstrip("0").rstrip(".") + unit
    return f"${v:,.0f}"


def _is_blank(v) -> bool:
    if v is None:
        return True
    try:
        if pd.isna(v):
            return True
    except (TypeError, ValueError):
        pass
    return isinstance(v, str) and not v.strip()


def _fmt_cell(col: str, v) -> str:
    """One value as readable text: money, whole numbers with commas, links, yes/no."""
    lc = col.lower()
    if isinstance(v, (bool,)) or str(type(v).__name__) == "bool_":
        return "Yes" if v else "No"
    if isinstance(v, str):
        if v.startswith("http"):
            return f'<a href="{v}" target="_blank">open</a>'
        return cap(v) if col in CAP_COLUMNS else v
    if isinstance(v, (int, float)) or hasattr(v, "item"):
        f = float(v)
        if lc.endswith("_usd") or "usd" in lc or "spend" in lc or lc in ("low", "high", "gap"):
            return _money(f)
        if "pct" in lc or "share" in lc:
            return f"{f:.0%}" if abs(f) <= 1.5 else f"{f:,.0f}%"
        if lc in ("year", "start_year", "target_season", "season"):
            return str(int(f))
        return f"{f:,.0f}" if abs(f - round(f)) < 1e-9 else f"{f:,.2f}"
    return str(v)


def export_button(df: pd.DataFrame, key: str, label: str = "Download this data (CSV)") -> None:
    """Raw rows for anyone who wants them, as a file. Nothing is shown as a spreadsheet on the page."""
    if df is None or df.empty:
        return
    st.download_button(label, df.to_csv(index=False).encode("utf-8"), file_name=f"rise_{key}.csv", mime="text/csv",
                       key=f"dl_{key}")


def listing(df: pd.DataFrame, key: str = "", limit: int = 12, title: str = None, export: bool = True) -> None:
    """Show rows as cards: a title, tags, and only the facts that exist. Blank fields are left out, not shown empty."""
    if df is None or df.empty:
        st.info("Nothing on record for this yet.")
        return
    cols = list(df.columns)
    tcol = title if title in cols else next((c for c in TITLE_COLS if c in cols), cols[0])
    scol = next((c for c in SUB_COLS if c in cols and c != tcol), None)
    key = key or f"l{abs(hash(tuple(cols))) % 10**8}"
    show_all = len(df) <= limit or st.toggle(f"Show all {len(df)}", key=f"all_{key}")
    cards = ""
    for _, r in (df if show_all else df.head(limit)).iterrows():
        head = r[tcol]
        head = "" if _is_blank(head) else (f'{head:,.0f}' if isinstance(head, float) else str(head))
        src = r["source_url"] if "source_url" in cols and not _is_blank(r.get("source_url")) else None
        if src and not str(head).startswith("<"):
            head = f'<a href="{src}" target="_blank">{head}</a>'
        sub = "" if scol is None or _is_blank(r[scol]) else f'<span class="sub">{r[scol]}</span>'
        pills = "".join(f'<span class="rise-pill">{r[c]}</span> ' for c in PILL_COLS if c in cols and c != tcol and not _is_blank(r[c]))
        facts = []
        for c in cols:
            if c in (tcol, scol, "id") or c in PILL_COLS or c in SKIP_COLS or c in TECH_COLUMNS or _is_blank(r[c]):
                continue
            facts.append(f'<span class="k">{cap(nice(c).replace("_", " "))}</span> <b>{_fmt_cell(c, r[c])}</b>')
        words = next((str(r[c]) for c in ("what_they_did", "summary", "why", "result_text", "note") if c in cols and not _is_blank(r[c])), "")
        if len(words) > 190:
            words = words[:187].rsplit(" ", 1)[0] + "…"
        lab = label_tier(r) if "label" in cols and not _is_blank(r.get("label")) else ""
        foot = " · ".join(x for x in (lab, f'<a href="{src}" target="_blank">source</a>' if src else "") if x)
        cards += ('<div class="rise-item"><div class="t">' + head + sub + "</div>"
                  + (f'<div class="p">{pills}</div>' if pills else "")
                  + (f'<div class="f">{" &nbsp;·&nbsp; ".join(facts)}</div>' if facts else "")
                  + (f'<div class="w">{words}</div>' if words else "")
                  + (f'<div class="m">{foot}</div>' if foot else "") + "</div>")
    st.markdown(f'<div class="rise-items">{cards}</div>'.replace("$", "&#36;"), unsafe_allow_html=True)
    if export:
        export_button(df, key)


def show(df: pd.DataFrame, key: str) -> None:
    """Rows as cards (see listing). Kept under the old name so every page uses the same look."""
    if df.empty:
        st.info("Nothing on record for this yet.")
        return
    listing(tidy_columns(df.copy()), key)


# ---------------------------------------------------------------- shared pieces used by many pages
def explain(text: str) -> None:
    """A plain-language sentence or two that says what the chart or cards show."""
    st.markdown(f'<div class="rise-explain">{text}</div>'.replace("$", "&#36;"), unsafe_allow_html=True)


def news_cards(df: pd.DataFrame, key: str, limit: int = 6) -> None:
    """Headlines as picture cards. When a feed supplied no picture, the card shows the publisher's name instead."""
    if df is None or df.empty:
        st.info("No headlines on record for this yet.")
        return
    df = df.sort_values("date", ascending=False)
    show_all = len(df) <= limit or st.toggle(f"Show all {len(df)} headlines", key=f"news_all_{key}")
    cards = ""
    for _, n in (df if show_all else df.head(limit)).iterrows():
        pub = urlparse(n["source_url"]).netloc.replace("www.", "") if isinstance(n["source_url"], str) else ""
        img = n.get("image_url")
        # the outlet's own picture from its feed, credited; when the feed gives none there is no picture, never a stand-in
        top = (f'<div class="img" style="background-image:url(\'{img}\')"><span class="cr">Photo: {pub}</span></div>'
               if isinstance(img, str) and img.startswith("http") else "")
        cards += (f'<a class="rise-news" href="{n["source_url"]}" target="_blank">{top}'
                  f'<div class="b"><div class="k">{n["date"]} · {cap(n["category"])}</div>'
                  f'<div class="h">{n["headline"]}</div><div class="s">{pub}</div></div></a>')
    st.markdown(f'<div class="rise-newsgrid">{cards}</div>'.replace("$", "&#36;"), unsafe_allow_html=True)


def news_tape(news: pd.DataFrame) -> pd.DataFrame:
    """The news table with the tape columns added: tags, who is named, dollar figure, why it matters, source tier."""
    return _news_tape(news, data["teams"], data["athletes"], data["deals"], data["athlete_deals"])


@st.cache_data(show_spinner=False)
def _news_tape(news, teams, athletes, deals, athlete_deals) -> pd.DataFrame:
    names = TapeNames(teams, athletes, deals, athlete_deals, list(load_brand_names()))
    tape = enrich_news(news, names, deals, athlete_deals)
    tape["publisher"] = tape["source_url"].map(lambda u: urlparse(u).netloc.replace("www.", "") if isinstance(u, str) else "")
    tape["tier"] = tape["source_url"].map(lambda u: source_tier(u) if isinstance(u, str) else "News")
    return tape


def load_brand_names() -> tuple:
    try:
        return tuple(pd.read_csv(Path(__file__).resolve().parent / "data" / "brand_domains.csv")["brand"].dropna())
    except Exception:  # noqa: BLE001
        return ()


def tape_cards(df: pd.DataFrame) -> None:
    """One row per headline: what it is about, who is named, the dollar figure in it and why it matters."""
    deal_name = {}
    for _, d in data["deals"].iterrows():
        deal_name[d["id"]] = d["partner"]
    for _, d in data["athlete_deals"].iterrows():
        deal_name[d["id"]] = d["brand"]
    out = ""
    for _, n in df.iterrows():
        pills = "".join(f'<span class="rise-pill">{t.split(": ")[1]}</span> ' for t in n["tags"][:5])
        who = n["teams"] + n["athletes"] + n["brands"] + [l for l in n["leagues"] if not n["teams"]]
        amt = (f'<span class="amt">{tape_usd(n["amount"])}</span> <span class="k">{"in the headline" if n["amount_from"] == "headline" else "published figure"}</span>'
               if pd.notna(n["amount"]) and n["amount"] >= 1000 else "")
        why = (f'<div class="w"><b>Why it matters:</b> {n["why"]}' + (' <span class="k">(automatic note)</span>' if n["why_auto"] else "") + '</div>') if n["why"] else ""
        rel = sorted({deal_name[i] for i in n["deal_ids"] if i in deal_name})
        related = f'<div class="k">Related deal in RISE: {", ".join(rel)}</div>' if rel else ""
        tier_cls = "off" if n["tier"] == "Official" else "nws"
        _img = n.get("image_url")
        pic = (f'<a class="pic" href="{n["source_url"]}" target="_blank" style="background-image:url(\'{_img}\')">'
               f'<span class="cr">Photo: {n["publisher"]}</span></a>') if isinstance(_img, str) and _img.startswith("http") else ""
        out += (f'<div class="rise-tape">{pic}<div class="m"><span class="tier {tier_cls}">{n["tier"]}</span> {n["date"]} · {n["publisher"]}</div>'
                f'<a class="h" href="{n["source_url"]}" target="_blank">{_html.escape(_html.unescape(n["headline"]))}</a>'
                + (f'<div class="p">{pills}</div>' if pills else "")
                + (f'<div class="who">{" · ".join(who)}{" &nbsp; " + amt if amt else ""}</div>' if who or amt else "")
                + why + related + '</div>')
    st.markdown(f'<div class="rise-tapes">{out}</div>'.replace("$", "&#36;"), unsafe_allow_html=True)


def deal_cards(df: pd.DataFrame, title_col: str, with_col: str = None, limit: int = 9, key: str = "deals") -> None:
    """Deals as cards. A price or a start date appears only when one was published."""
    if df is None or df.empty:
        st.info("No deals on record for this yet.")
        return
    show_all = len(df) <= limit or st.toggle(f"Show all {len(df)} deals", key=f"deals_all_{key}")
    cards = ""
    for _, d in (df if show_all else df.head(limit)).iterrows():
        facts = []
        if pd.notna(d.get("value_usd")):
            facts.append(f'<span class="k">Reported value</span> <b>{_short_usd(d["value_usd"])}</b>')
        if isinstance(d.get("start_date"), str) and d["start_date"]:
            facts.append(f'<span class="k">Started</span> <b>{d["start_date"][:7]}</b>')
        if isinstance(d.get("term"), str) and d["term"]:
            facts.append(f'<span class="k">Term</span> <b>{d["term"]}</b>')
        sub = f'<span class="sub">with {d[with_col]}</span>' if with_col and isinstance(d.get(with_col), str) and d[with_col] else ""
        note = d.get("note") if isinstance(d.get("note"), str) else ""
        note = (note[:150].rsplit(" ", 1)[0] + "…") if len(note) > 150 else note
        cards += (f'<div class="rise-item"><div class="t"><a href="{d["source_url"]}" target="_blank">{d[title_col]}</a>{sub}</div>'
                  f'<div class="p"><span class="rise-pill">{d["industry"]}</span> <span class="rise-pill">{d["deal_type"]}</span></div>'
                  + (f'<div class="f">{" &nbsp;·&nbsp; ".join(facts)}</div>' if facts else "")
                  + (f'<div class="w">{cap(note)}</div>' if note else "")
                  + f'<div class="m">{label_tier(d)} · <a href="{d["source_url"]}" target="_blank">source</a></div></div>')
    st.markdown(f'<div class="rise-items">{cards}</div>'.replace("$", "&#36;"), unsafe_allow_html=True)


def metric_row(items: list) -> None:
    """Headline numbers. Anything with no data is left out, so there are no empty boxes."""
    items = [x for x in items if x and x[1] not in (None, "", "—")]
    if not items:
        return
    for col, it in zip(st.columns(len(items)), items):
        col.metric(it[0], it[1], help=it[2] if len(it) > 2 else None)


def views_chart(entity: str, height: int = 260):
    """Weekly average of daily Wikipedia page views for one team or athlete."""
    fi = data["fan_interest"]
    pv = fi[(fi["metric"] == "wikipedia_pageviews") & (fi["entity"] == entity)] if not fi.empty else fi
    if pv.empty:
        return None
    wk = pv.assign(date=pd.to_datetime(pv["date"])).set_index("date")["value"].resample("W").mean().reset_index()
    return alt.Chart(wk).mark_area(line={"color": VIOLET, "strokeWidth": 2.5}, color=DIM, opacity=.55).encode(
        x=alt.X("date:T", title=None), y=alt.Y("value:Q", title="Wikipedia page views a day"),
        tooltip=[alt.Tooltip("date:T", title="Week ending"), alt.Tooltip("value:Q", format=",.0f", title="Views a day")]).properties(height=height)


def range_bars(rows: list, top: float = None) -> str:
    """Horizontal range bars as HTML. rows: (label, low, high, note). Used for estimates, so no single number is implied."""
    rows = [r for r in rows if r[1] is not None and not pd.isna(r[1])]
    if not rows:
        return ""
    top = top or max(r[2] for r in rows) or 1
    out = ""
    for label, lo, hi, note in rows:
        left, width = lo / top * 100, max((hi - lo) / top * 100, 1.2)
        out += (f'<div class="rise-range"><div class="l">{label}<span>{note}</span></div>'
                f'<div class="track"><div class="seg" style="left:{left:.1f}%;width:{min(width, 100 - left):.1f}%"></div></div>'
                f'<div class="v">{_short_usd(lo)} – {_short_usd(hi)}</div></div>')
    return out.replace("$", "&#36;")


METHOD_NAMES = {"cited_media": ("What media have reported", "off-court earnings figures published by outlets such as Forbes or Sportico"),
                "deals": ("Deals on record", "published deal prices, plus a typical range for each deal with no price"),
                "social": ("Social following", "followers multiplied by a typical yearly earning per follower"),
                "attention": ("Search attention", "Wikipedia page views multiplied by a value per view")}


def card_grid(cards: list[str], per_row: int = 3) -> None:
    """Show short text cards in a grid instead of a spreadsheet."""
    for i in range(0, len(cards), per_row):
        cols = st.columns(per_row)
        for col, body in zip(cols, cards[i:i + per_row]):
            with col.container(border=True):
                st.markdown(body, unsafe_allow_html=True)


def _src(url, text="source") -> str:
    return f"[{text}]({url})" if isinstance(url, str) and url else ""


def add_team_name(df: pd.DataFrame, teams: pd.DataFrame) -> pd.DataFrame:
    if "team_id" not in df or df.empty:
        return df
    names = teams.set_index("id")["name"]
    out = df.copy()
    out.insert(out.columns.get_loc("team_id") + 1, "team", out["team_id"].map(names))
    return out


def fmt_usd(v) -> str:
    return "Not disclosed" if pd.isna(v) else f"${v:,.0f}"


# ---------------------------------------------------------------- filters
def apply_filters(df: pd.DataFrame, table: str, f: dict, teams: pd.DataFrame,
                  athletes: pd.DataFrame) -> pd.DataFrame:
    out = df
    if out.empty:
        return out
    if not f["examples"]:
        out = out[~out["id"].astype(str).str.upper().str.startswith("EX-")]
    if f["teams"]:
        team_ids = set(teams[teams["name"].isin(f["teams"])]["id"])
        if table == "teams":
            out = out[out["id"].isin(team_ids)]
        elif table == "deals":
            mask = out["team_id"].isin(team_ids)
            if f["league_deals"]:
                mask |= out["team_id"].isna()
            out = out[mask]
        elif "team_id" in out:
            out = out[out["team_id"].isin(team_ids)]
        elif table == "fan_interest":
            # team names plus the names of athletes on those teams
            athlete_names = set(athletes[athletes["team_id"].isin(team_ids)]["name"]) if not athletes.empty else set()
            out = out[out["entity"].isin(set(f["teams"]) | athlete_names)]
        # activation_metrics / athlete_deals / athlete_cited_values follow their parent table (below)
    if f["industries"] and table in ("deals", "athlete_deals"):
        out = out[out["industry"].isin(f["industries"])]
    if f["labels"] and "label" in out:
        out = out[out["label"].isin(f["labels"])]
    if f["date_range"] and "as_of_date" in out:
        start, end = f["date_range"]
        d = pd.to_datetime(out["as_of_date"], errors="coerce")
        out = out[d.isna() | ((d >= pd.Timestamp(start)) & (d <= pd.Timestamp(end)))]
    return out


# ---------------------------------------------------------------- app shell (navigation, search, filters)
ensure_db()
data = all_tables()
teams_df = data["teams"]

# ---- the shared web page looks up team and athlete pictures once per visit
if IS_WEB and not (DATA_DIR / "images.csv").exists() and not st.session_state.get("_img_tried"):
    st.session_state["_img_tried"] = True
    try:
        fetch_images_in_browser()
    except Exception:  # noqa: BLE001  (no pictures: initials and colour badges are shown instead)
        pass

# ---- check the news feeds automatically: when RISE starts, then at most every 3 hours
if not IS_WEB and news_is_stale(3) and not st.session_state.get("_auto_news_tried"):
    st.session_state["_auto_news_tried"] = True
    with st.spinner("Checking for new headlines..."):
        try:
            _auto = fetch_news(data["teams"]["name"].tolist(), data["athletes"]["name"].tolist(), timeout=10)
            mark_fetched()
            if _auto.added:
                load_all()
                read_table.clear()
                data = all_tables()
                teams_df = data["teams"]
                st.toast(f"{_auto.added} new headline(s) added to News.")
        except Exception:  # noqa: BLE001  (offline or a feed problem must never stop the app)
            mark_fetched()

st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Montserrat:wght@400;500;600;700;800&family=Playfair+Display:wght@400;500;600;700&display=swap');
html, body, .stApp, [data-testid="stMarkdownContainer"], button, input, textarea {font-family: 'Montserrat', system-ui, sans-serif;}
.block-container {padding-top: 5rem; padding-bottom: 2rem; max-width: 1320px;}
h1, h2, h3 {font-family: 'Montserrat', sans-serif !important; letter-spacing: -.01em; color: #ede5e0;}
h1 {font-size: 1.6rem !important;} h2 {font-size: 1.3rem !important;} h3 {font-size: 1.12rem !important;}
h4 {font-family: 'Montserrat', sans-serif !important; font-size: 1.05rem !important; font-weight: 700; color: #ede5e0;
    border-top: 3px solid #e2b354; padding-top: .7rem !important; margin-top: 1.1rem; letter-spacing: -.01em;}
a {color: #e2b354;}
/* top bar */
[data-testid="stHeader"] {background: #2b3750 !important; border-bottom: 1px solid #5a6c93;}
[data-testid="stHeaderLogo"] {height: 1.8rem !important; margin-right: 1.4rem;}
[data-testid="stTopNavLink"] {border-radius: 999px !important; background: transparent !important; padding: .35rem .85rem !important; margin: 0 .05rem;}
[data-testid="stTopNavLink"] span, [data-testid="stTopNavLink"] p {color: #dfe3ea !important; font-weight: 600 !important; font-size: .92rem !important;}
[data-testid="stTopNavLink"]:hover span, [data-testid="stTopNavLink"]:hover p {color: #ffffff !important;}
[data-testid="stTopNavLink"][aria-current="page"] {background: #e2b354 !important;}
[data-testid="stTopNavLink"][aria-current="page"] span, [data-testid="stTopNavLink"][aria-current="page"] p {color: #2b3750 !important;}
[data-testid="stHeader"] button, [data-testid="stHeader"] svg {color: #dfe3ea !important; fill: #dfe3ea;}
[data-testid="stSidebarCollapsedControl"], [data-testid="stExpandSidebarButton"] {display: none !important;}
/* page and panels */
.stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] {background: #3a4a68;}
[data-testid="stVerticalBlockBorderWrapper"], [data-testid="stExpander"] details, [data-testid="stForm"] {background: #445478; border-radius: 8px; border-color: #5a6c93 !important;}
[class*="st-key-panel"] {background: #445478; border: 1px solid #5a6c93; border-top: 3px solid #e2b354; border-radius: 0 0 8px 8px;
    padding: .9rem 1.2rem 1.1rem;}
div[data-baseweb="select"] > div, div[data-baseweb="input"], div[data-baseweb="base-input"], div[data-baseweb="textarea"],
[data-testid="stNumberInputContainer"], [data-testid="stDateInputField"] {background: #445478 !important;}
div[data-baseweb="select"] > div, [data-testid="stTextInputRootElement"], [data-testid="stNumberInputContainer"] {border: 1px solid #6a7ca3 !important;}
.st-key-searchbar div[data-baseweb="select"] > div {border-radius: 999px !important; min-height: 2.9rem; padding-left: .6rem;}
.stButton button, .stDownloadButton button, [data-testid="stPopover"] button {border-radius: 999px; font-weight: 600; border: 1px solid #6a7ca3;
    background: #445478; color: #ede5e0;}
.stButton button:hover, .stDownloadButton button:hover, [data-testid="stPopover"] button:hover {border-color: #e2b354; color: #e2b354;}
[class*="st-key-start_"] button {background: #e2b354; color: #2b3750; border: none; padding: .65rem 1rem;}
[class*="st-key-start_"] button:hover {background: #edca85; color: #2b3750;}
[class*="st-key-start_"] button p {font-weight: 700;}
/* numbers */
[data-testid="stMetric"] {background: #445478; border: 1px solid #5a6c93; border-top: 3px solid #e2b354; border-radius: 0 0 8px 8px; padding: 14px 18px;}
[data-testid="stMetricValue"] {font-family: 'Montserrat', sans-serif; font-size: 1.75rem; font-weight: 700; color: #ede5e0; letter-spacing: -.02em;}
[data-testid="stMetricLabel"] p {color: #b9d1f0; font-size: .72rem !important; letter-spacing: .08em; text-transform: uppercase; font-weight: 600;}
.rise-title {font-family: 'Montserrat', sans-serif; font-size: 2.1rem; font-weight: 700; color: #ede5e0; letter-spacing: -.015em;
    margin: 1rem 0 0; line-height: 1.15;}
.rise-sub {color: #dfe3ea; font-size: 1rem; margin: .3rem 0 1.2rem; max-width: 60rem;}
.rise-hero {font-family: 'Montserrat', sans-serif; font-size: 3.6rem; font-weight: 700; color: #ede5e0; letter-spacing: -.02em; line-height: 1.02;}
.rise-eyebrow {font-size: .72rem; letter-spacing: .1em; text-transform: uppercase; font-weight: 700; color: #e2b354;}
.rise-bigs {display: grid; grid-template-columns: 1fr 1fr; border-top: 3px solid #ede5e0;}
.rise-bigs > div {padding: 1rem 0 1rem 0; border-bottom: 1px solid #5a6c93;}
.rise-bigs > div:nth-child(even) {padding-left: 1.5rem; border-left: 1px solid #5a6c93;}
.rise-bigs > div:nth-last-child(-n+2) {border-bottom: none;}
.rise-bigs .n {font-family: 'Montserrat', sans-serif; font-size: 2.7rem; font-weight: 700; letter-spacing: -.015em; line-height: 1; color: #ede5e0;}
.rise-bigs > div:first-child .n {color: #e2b354;}
.rise-bigs .l {font-size: .7rem; letter-spacing: .08em; text-transform: uppercase; font-weight: 600; color: #b9d1f0; margin-top: .5rem;}
.rise-head {background: #445478; border: 1px solid #5a6c93; border-top: 3px solid #e2b354; border-radius: 0 0 8px 8px;
    padding: 1rem 1.3rem 1.1rem; margin: .8rem 0 .8rem;}
.rise-head .name {font-family: 'Montserrat', sans-serif; font-size: 2.2rem; font-weight: 700; color: #ede5e0; letter-spacing: -.015em;}
.rise-chip {display: inline-block; background: #55678c; color: #edca85; border-radius: 999px; padding: 2px 11px;
            font-size: .76rem; font-weight: 600; margin: 6px 6px 0 0;}
.rise-note {background: #2b2410; border: 1px solid #5c4a12; color: #f1d98a; border-radius: 6px; padding: 4px 10px;
            font-size: .8rem; margin-bottom: .5rem;}
.rise-panel-t {display: flex; justify-content: space-between; align-items: baseline; font-family: 'Montserrat', sans-serif;
    font-size: 1.15rem; font-weight: 700; color: #ede5e0; letter-spacing: -.01em; margin-bottom: .1rem;}
.rise-panel-t small {font-family: 'Montserrat', sans-serif; font-size: .7rem; letter-spacing: .08em; text-transform: uppercase; color: #b9d1f0; font-weight: 600;}
.rise-row {padding: .55rem 0; border-bottom: 1px solid #4d5f86;}
.rise-row a {color: #ede5e0; font-weight: 600; text-decoration: none;}
.rise-row a:hover {color: #e2b354;}
.rise-row .meta {color: #b9d1f0; font-size: .8rem;}
table.rise-table {width: 100%; border-collapse: collapse; font-size: .9rem;}
table.rise-table th {text-align: left; font-size: .68rem; letter-spacing: .08em; text-transform: uppercase; color: #b9d1f0;
    font-weight: 600; padding: .5rem .4rem; border: none; border-bottom: 1px solid #5a6c93; background: transparent;}
table.rise-table td {padding: .6rem .4rem; border: none; border-bottom: 1px solid #4d5f86; color: #ede5e0; background: transparent;}
table.rise-table tr {background: transparent !important;}
table.rise-table tr:last-child td {border-bottom: none;}
table.rise-table td.num, table.rise-table th.num {text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums;}
table.rise-table td.name {font-weight: 600; color: #ede5e0;}
table.rise-table td.name a {color: #ede5e0; text-decoration: none;} table.rise-table td.name a:hover {color: #e2b354;}
.rise-up {color: #7fe3a8; font-weight: 700;} .rise-down {color: #ff9d94; font-weight: 700;}
.rise-pill {font-size: .7rem; font-weight: 600; padding: 2px 9px; border-radius: 999px; background: #55678c; color: #edca85; white-space: nowrap;}
.rise-bar {display: grid; grid-template-columns: 8.5rem 1fr 2rem; align-items: center; gap: .7rem; font-size: .85rem; padding: .28rem 0; color: #ede5e0;}
.rise-bar .track {height: 12px; background: #4d5f86; border-radius: 2px;} .rise-bar .fill {height: 12px; background: #e2b354; border-radius: 2px;}
.rise-band {background: #55678c; border-radius: 14px; padding: 1.5rem 1.8rem; display: grid; grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 2rem; margin: .6rem 0 1.2rem;}
.rise-band .k {font-size: .68rem; letter-spacing: .1em; text-transform: uppercase; font-weight: 700; color: #edca85;}
.rise-band a {display: block; color: #ffffff !important; font-family: 'Montserrat', sans-serif; font-size: 1.15rem; font-weight: 600;
    line-height: 1.3; margin-top: .5rem; text-decoration: none;}
.rise-band a:hover {color: #e2b354 !important;}
@media (max-width: 900px) {.rise-band {grid-template-columns: 1fr;} .rise-hero {font-size: 2.4rem;}}
/* main titles in Playfair Display */
h1, h2, h3, h4, .rise-title, .rise-hero, .rise-head .name, .rise-panel-t {font-family: 'Playfair Display', Georgia, serif !important;
    letter-spacing: 0 !important; font-weight: 600 !important;}
.rise-panel-t small {font-family: 'Montserrat', sans-serif !important;}
.rise-hero {font-weight: 500 !important; font-size: 3.9rem;}
.rise-title {font-size: 2.3rem;}
h4 {font-size: 1.25rem !important;}
.rise-panel-t {font-size: 1.3rem;}
/* moving tickers */
.rise-tick {display: flex; align-items: stretch; background: #445478; border: 1px solid #5a6c93; border-radius: 8px; overflow: hidden; margin-bottom: .55rem;}
.rise-tick-label {flex: none; display: flex; align-items: center; gap: .45rem; padding: 0 .95rem; background: #e2b354; color: #2b3750;
    font-weight: 800; font-size: .7rem; letter-spacing: .12em;}
.rise-tick-view {overflow: hidden; flex: 1; padding: .6rem 0;}
.rise-tick-track {display: inline-flex; white-space: nowrap; width: max-content; animation: rise-scroll linear infinite;}
.rise-tick-track > span {display: inline-flex; gap: 2.6rem; padding-right: 2.6rem; align-items: center;}
.rise-tick:hover .rise-tick-track {animation-play-state: paused;}
.rise-tick b {color: #e2b354; font-weight: 700; margin-right: .4rem;}
.rise-tick a {color: #ede5e0 !important; text-decoration: none; font-weight: 600;} .rise-tick a:hover {color: #e2b354 !important;}
.rise-tick .meta {color: #b9d1f0; font-size: .78rem; margin-left: .5rem;}
.rise-tick .it {font-size: .9rem; color: #ede5e0;}
.rise-live {width: 8px; height: 8px; border-radius: 50%; background: #2b3750; animation: rise-pulse 1.6s ease-in-out infinite;}
@keyframes rise-scroll {from {transform: translateX(0);} to {transform: translateX(-50%);}}
@keyframes rise-pulse {0%, 100% {opacity: 1;} 50% {opacity: .25;}}
@media (prefers-reduced-motion: reduce) {.rise-tick-track {animation: none;} .rise-tick-view {overflow-x: auto;} .rise-live {animation: none;}}
.rise-pill, .rise-bar > div:first-child, .rise-chip {text-transform: capitalize;}
/* ranked bars and owner flows */
.rise-rank {display: grid; grid-template-columns: 15rem 1fr 6rem 5rem; gap: 1rem; align-items: center; padding: .5rem 0; border-bottom: 1px solid #4d5f86;}
.rise-rank:last-child {border-bottom: none;}
.rise-rank .l {font-weight: 600; color: #ede5e0; font-size: .92rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;}
.rise-rank .track {position: relative; height: 14px; background: #2b3750; border-radius: 7px;}
.rise-rank .fill {height: 14px; background: #e2b354; border-radius: 7px;}
.rise-rank .v {text-align: right; font-weight: 700; color: #ede5e0; font-variant-numeric: tabular-nums; white-space: nowrap;}
.rise-rank .x {text-align: right; font-size: .88rem; white-space: nowrap;}
.rise-dot {display: inline-block; width: 12px; height: 12px; border-radius: 50%; vertical-align: middle;}
.rise-dot.abs {position: absolute; top: -1px; width: 16px; height: 16px; margin-left: -8px; border: 2px solid #3a4a68;}
.rise-flow {display: grid; grid-template-columns: 1.3fr 8.5rem 1.2fr 5rem 1.6fr; gap: .6rem; align-items: center; padding: .55rem 0; border-bottom: 1px solid #4d5f86;}
.rise-flow:last-child {border-bottom: none;}
.rise-flow.head {font-size: .68rem; letter-spacing: .08em; text-transform: uppercase; color: #b9d1f0; font-weight: 600; border-bottom: 1px solid #5a6c93;}
.rise-flow .box {background: #3a4a68; border: 1px solid #5a6c93; border-radius: 8px; padding: .5rem .8rem; font-weight: 700; color: #ede5e0; font-size: .93rem;}
.rise-flow .box a {color: #ede5e0; text-decoration: none;} .rise-flow .box a:hover {color: #e2b354;}
.rise-flow .box small {display: block; font-weight: 400; color: #b9d1f0; font-size: .76rem; margin-top: .1rem;}
.rise-flow .box.team {border-color: #e2b354;}
.rise-flow .arr {text-align: center; font-size: .72rem; color: #b9d1f0; border-bottom: 2px solid #e2b354; padding-bottom: .2rem; position: relative;}
.rise-flow .arr::after {content: "▶"; position: absolute; right: -2px; bottom: -9px; color: #e2b354; font-size: .7rem;}
.rise-flow .arr.dash {border-bottom-style: dotted;}
.rise-flow .other {line-height: 2;} .rise-flow .other.none {color: #c9cfdb; font-size: .8rem;}
@media (max-width: 900px) {.rise-flow, .rise-rank, .rise-range {grid-template-columns: 1fr !important;} .rise-flow .arr::after {display: none;}}
/* explanations, news cards and range bars */
.rise-explain {background: #445478; border-left: 3px solid #e2b354; border-radius: 0 8px 8px 0; padding: .8rem 1.1rem; color: #ede5e0;
    font-size: .98rem; line-height: 1.6; margin: .4rem 0 1rem; max-width: 62rem;}
.rise-explain b {color: #edca85;}
.rise-newsgrid {display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: .9rem; margin: .3rem 0 .8rem;}
a.rise-news {display: block; background: #445478; border: 1px solid #5a6c93; border-radius: 10px; overflow: hidden; text-decoration: none !important;}
a.rise-news:hover {border-color: #e2b354;}
.rise-news .img {height: 150px; background-size: cover; background-position: center; background-color: #2b3750;}
.rise-news .img, .rise-tape .pic {position: relative;}
.rise-news .img .cr, .rise-tape .pic .cr {position: absolute; right: 0; bottom: 0; background: rgba(43,55,80,.85); color: #ede5e0; font-size: .62rem; padding: 2px 7px; border-top-left-radius: 6px;}
.rise-tape .pic {display: block; height: 170px; margin: -.8rem -1rem .7rem; background-size: cover; background-position: center; background-color: #2b3750; border-radius: 8px 8px 0 0;}
.rise-news .img.ph span {font-family: 'Playfair Display', serif; font-size: 1.35rem; letter-spacing: .12em; color: #e2b354;}
.rise-news .b {padding: .8rem 1rem .9rem;}
.rise-news .k {font-size: .68rem; letter-spacing: .1em; text-transform: uppercase; font-weight: 700; color: #edca85;}
.rise-news .h {color: #ede5e0; font-weight: 600; font-size: .98rem; line-height: 1.35; margin-top: .35rem;}
.rise-news .s {color: #b9d1f0; font-size: .76rem; margin-top: .45rem;}
.rise-range {display: grid; grid-template-columns: 16rem 1fr 9.5rem; gap: 1rem; align-items: center; padding: .6rem 0; border-bottom: 1px solid #4d5f86;}
.rise-range .l {font-weight: 700; color: #ede5e0; font-size: .95rem;}
.rise-range .l span {display: block; font-weight: 400; color: #b9d1f0; font-size: .76rem; line-height: 1.35; margin-top: .15rem;}
.rise-range .track {position: relative; height: 14px; background: #2b3750; border-radius: 7px;}
.rise-range .seg {position: absolute; top: 0; height: 14px; background: #e2b354; border-radius: 7px;}
.rise-range .v {text-align: right; font-weight: 700; color: #edca85; font-variant-numeric: tabular-nums; white-space: nowrap;}
/* card listings (used instead of spreadsheet tables) */
.rise-tapes {display: grid; grid-template-columns: repeat(auto-fill, minmax(420px, 1fr)); gap: .7rem; margin: .4rem 0 .8rem;}
.rise-tape {background: #445478; border: 1px solid #5a6c93; border-left: 3px solid #e2b354; border-radius: 8px; padding: .8rem 1rem;}
.rise-tape .m, .rise-move .m {font-size: .74rem; color: #b9d1f0;}
.rise-tape .h, .rise-move .h {display: block; font-weight: 600; color: #ede5e0 !important; font-size: 1rem; line-height: 1.35; margin: .3rem 0; text-decoration: none;}
.rise-tape .h:hover, .rise-move .h:hover {color: #edca85 !important;}
.rise-tape .p {margin: .3rem 0;}
.rise-tape .who {font-size: .84rem; color: #ede5e0; margin: .3rem 0;}
.rise-tape .amt {font-weight: 700; color: #e2b354; font-size: 1rem;}
.rise-tape .k {font-size: .74rem; color: #b9d1f0;}
.rise-tape .w, .rise-move .w {font-size: .84rem; color: #d9dfea; line-height: 1.45; margin-top: .3rem;}
.rise-tape .tier {font-size: .66rem; font-weight: 700; letter-spacing: .06em; text-transform: uppercase; padding: 1px 7px; border-radius: 4px; margin-right: .3rem;}
.rise-tape .tier.off {background: #e2b354; color: #3a4a68;}
.rise-tape .tier.nws {background: #2b3750; color: #b9d1f0;}
.rise-panel {background: #445478; border: 1px solid #5a6c93; border-radius: 8px; padding: .4rem 1.2rem;}
.rise-panel.wide .rise-rank {grid-template-columns: 15rem 1fr 5rem 11rem;}
.rise-move {display: grid; grid-template-columns: 2rem 8rem 1fr; gap: 1rem; align-items: start; padding: .8rem 0; border-bottom: 1px solid #4d5f86;}
.rise-move:last-child {border-bottom: none;}
.rise-move .n {color: #b9d1f0; font-weight: 700; padding-top: .35rem;}
.rise-move .a {font-family: 'Playfair Display', serif; font-size: 1.7rem; font-weight: 700; color: #e2b354; line-height: 1.2;}
.rise-est-banner {display: flex; flex-wrap: wrap; gap: .6rem; align-items: center; background: #2b3750; border: 1px solid #e2b354; border-radius: 8px; padding: .7rem 1rem; margin: .4rem 0 .8rem;}
.rise-est-banner .tag {font-size: .72rem; font-weight: 700; letter-spacing: .06em; padding: 3px 10px; border-radius: 4px; background: #e2b354; color: #3a4a68; white-space: nowrap;}
.rise-est-banner .tag.cLow {background: #ff9d94;} .rise-est-banner .tag.cMedium {background: #edca85;} .rise-est-banner .tag.cHigh {background: #7fe3a8;}
.rise-est-banner .t {font-size: .88rem; color: #ede5e0; flex: 1 1 24rem;}
.rise-est {display: grid; grid-template-columns: 13rem 1fr 8rem 10rem 4.5rem; gap: 1rem; align-items: center; padding: .55rem 0; border-bottom: 1px solid #4d5f86;}
.rise-est:last-child {border-bottom: none;}
.rise-est .l {font-weight: 600; color: #ede5e0; font-size: .92rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;}
.rise-est .track {position: relative; height: 14px; background: #2b3750; border-radius: 7px;}
.rise-est .rng {position: absolute; top: 0; height: 14px; background: #e2b354; opacity: .55; border-radius: 7px;}
.rise-est .mid {position: absolute; top: -2px; width: 4px; height: 18px; background: #e2b354; border-radius: 2px;}
.rise-est .last {position: absolute; top: -3px; width: 2px; height: 20px; background: #ede5e0;}
.rise-est .v {text-align: right; font-weight: 700; color: #ede5e0; font-variant-numeric: tabular-nums; white-space: nowrap; font-size: .9rem;}
.rise-est .v span {display: block; font-weight: 400; font-size: .66rem; color: #b9d1f0;}
.rise-est .x {text-align: right; font-weight: 700; white-space: nowrap;}
@media (max-width: 900px) {.rise-est {grid-template-columns: 1fr 1fr;}}
.rise-item.lab-Rumor {border-left: 3px solid #ff9d94;} .rise-item.lab-Confirmed {border-left: 3px solid #7fe3a8;} .rise-item.lab-Reported {border-left: 3px solid #e2b354;}
.rise-wsgrid {display: grid; gap: 4px; align-items: center; background: #445478; border: 1px solid #5a6c93; border-radius: 8px; padding: 1rem 1.2rem; margin: .3rem 0 .8rem; overflow-x: auto;}
.rise-wsgrid .h {height: 7.5rem; position: relative;}
.rise-wsgrid .h span {position: absolute; bottom: .3rem; left: 50%; transform-origin: left bottom; transform: rotate(-55deg); white-space: nowrap; font-size: .72rem; color: #b9d1f0; font-weight: 600;}
.rise-wsgrid .t {font-size: .86rem; font-weight: 600; color: #ede5e0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;}
.rise-wsgrid .c {height: 26px; border-radius: 5px; background: #2b3750; text-align: center; font-size: .72rem; font-weight: 700; line-height: 26px; color: #3a4a68;}
.rise-wsgrid .c.on {background: #e2b354;}
.rise-wsgrid .n {font-size: .72rem; color: #b9d1f0; text-align: right; white-space: nowrap;}
.rise-seg {display: flex; height: 22px; border-radius: 6px; overflow: hidden; background: #2b3750;}
.rise-seg.slim {height: 12px; border-radius: 6px;}
.rise-segkey {display: flex; flex-wrap: wrap; gap: 1.2rem; margin-top: .6rem; font-size: .84rem; color: #ede5e0;}
.rise-segkey i {display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: .4rem;}
.rise-trust {display: grid; grid-template-columns: 15rem 4rem 1fr 7rem 7rem; gap: 1rem; align-items: center; padding: .5rem 0; border-bottom: 1px solid #4d5f86;}
.rise-trust:last-child {border-bottom: none;}
.rise-trust .l {font-weight: 600; color: #ede5e0; font-size: .9rem;} .rise-trust .l .k {font-size: .66rem; color: #b9d1f0; font-weight: 400; margin-left: .3rem;}
.rise-trust .v {text-align: right; font-weight: 700; color: #ede5e0; font-variant-numeric: tabular-nums;}
.rise-trust .d {text-align: right; font-size: .82rem; color: #ede5e0; font-variant-numeric: tabular-nums;} .rise-trust .d span {display: block; font-size: .64rem; color: #b9d1f0;}
@media (max-width: 900px) {.rise-trust {grid-template-columns: 1fr 1fr;}}
.rise-items {display: grid; grid-template-columns: repeat(auto-fill, minmax(360px, 1fr)); gap: .7rem; margin: .3rem 0 .6rem;}
.rise-item {background: #445478; border: 1px solid #5a6c93; border-radius: 8px; padding: .8rem 1rem;}
.rise-item .t {font-weight: 700; color: #ede5e0; font-size: 1rem; line-height: 1.3;}
.rise-item .t a {color: #ede5e0; text-decoration: none;} .rise-item .t a:hover {color: #e2b354;}
.rise-item .sub {display: block; font-weight: 500; font-size: .8rem; color: #b9d1f0; margin-top: .1rem;}
.rise-item .p {margin-top: .45rem; line-height: 1.9;}
.rise-item .f {margin-top: .45rem; font-size: .86rem; color: #ede5e0; line-height: 1.6;}
.rise-item .f .k {color: #b9d1f0; font-size: .72rem; letter-spacing: .06em; text-transform: uppercase; font-weight: 600;}
.rise-item .f b {color: #e2b354; font-weight: 700;}
.rise-item .w {margin-top: .4rem; font-size: .84rem; color: #dfe3ea;}
.rise-item .m {margin-top: .45rem; font-size: .76rem; color: #b9d1f0;}
/* scrolling fan list */
.rise-vview {height: 300px; overflow: hidden;}
.rise-vtrack {animation: rise-vscroll 45s linear infinite;}
.rise-vview:hover .rise-vtrack {animation-play-state: paused;}
.rise-vrow {display: grid; grid-template-columns: 1.6fr .8fr .9fr .8fr; gap: .5rem; padding: .55rem .2rem; border-bottom: 1px solid #4d5f86;
    font-size: .9rem; color: #ede5e0; font-variant-numeric: tabular-nums;}
.rise-vrow span {text-align: right;} .rise-vrow .nm {text-align: left; font-weight: 600; color: #ede5e0;}
.rise-vrow.head {font-size: .68rem; letter-spacing: .08em; text-transform: uppercase; color: #b9d1f0; font-weight: 600; border-bottom: 1px solid #5a6c93;}
.rise-vrow.head .nm {color: #b9d1f0;}
@keyframes rise-vscroll {from {transform: translateY(0);} to {transform: translateY(-50%);}}
@media (prefers-reduced-motion: reduce) {.rise-vtrack {animation: none;} .rise-vview {overflow-y: auto;}}
/* section tabs */
.st-key-subnav {margin-top: .5rem;}
.st-key-subnav div[role="radiogroup"] {gap: .35rem;}
.st-key-subnav label[data-baseweb="radio"] {padding: .4rem 1rem; margin: 0; border-radius: 999px; background: #445478; border: 1px solid #5a6c93;}
.st-key-subnav label[data-baseweb="radio"] > div:first-child {display: none;}
.st-key-subnav label[data-baseweb="radio"] p {color: #dfe3ea; font-weight: 600; font-size: .9rem;}
.st-key-subnav label[data-baseweb="radio"]:hover {border-color: #e2b354;}
.st-key-subnav label[data-baseweb="radio"]:has(input:checked) {background: #e2b354; border-color: #e2b354;}
.st-key-subnav label[data-baseweb="radio"]:has(input:checked) p {color: #2b3750;}
/* the same tabs in newer Streamlit, which builds radio buttons differently */
.st-key-subnav label[data-testid="stRadioOption"] {padding: .4rem 1rem; margin: 0; border-radius: 999px; background: #445478; border: 1px solid #5a6c93; cursor: pointer;}
.st-key-subnav label[data-testid="stRadioOption"] > div > div:first-child:not([data-testid]) {display: none;}
.st-key-subnav label[data-testid="stRadioOption"] p {color: #dfe3ea; font-weight: 600; font-size: .9rem;}
.st-key-subnav label[data-testid="stRadioOption"]:hover {border-color: #e2b354;}
.st-key-subnav label[data-testid="stRadioOption"]:has(input:checked) {background: #e2b354; border-color: #e2b354;}
.st-key-subnav label[data-testid="stRadioOption"]:has(input:checked) p {color: #2b3750;}
</style>
""", unsafe_allow_html=True)

# Nine menu items on the left. Sections with several pages show them as tabs across the top.
NAV = {
    "Home": ["Dashboard", "Trust"],
    "News": ["News"],
    "Ask RISE": ["Ask RISE"],
    "Teams": ["Teams", "Team profile", "Arenas", "Fan interest", "Estimates"],
    "Athletes": ["Athletes", "Athlete profile", "Athlete deals", "Athlete value"],
    "Owners & value": ["Transactions", "Valuations", "Multiples", "Valuation gaps", "Owners", "Owner map", "Expansion"],
    "Deals": ["Deals", "Industries", "Whitespace"],
    "Campaign tools": ["Planner", "Find sponsors", "Renewal pack", "Events", "Campaign results", "Brand fit", "Who to follow", "Reports"],
    "Data": ["Add or edit data", "Install update", "Sources", "Data checks"],
}
if WEB_LIMITED:      # the public web page shows five summary pages only: no news, no fan data, no editing tools
    NAV = {"Home": ["Multiples", "Transactions", "Whitespace", "Renewal pack", "Trust"]}
MENU = ({"": ["Home"]} if WEB_LIMITED else
        {"": ["Home", "News", "Ask RISE"], "Explore": ["Teams", "Athletes", "Owners & value", "Deals"],
         "Plan": ["Campaign tools"], "Admin": ["Data"]})
SECTION_OF = {n: sec for sec, names in NAV.items() for n in names}
TAB_LABEL = {"Events": "Events & bids", "Trust": "Trust & method", "Whitespace": "Open categories", "Transactions": "Ownership deals", "Multiples": "Revenue multiples", "Who to follow": "Influencers", "Teams": "All teams", "Athletes": "All athletes", "Deals": "Team and league deals", "Planner": "Activation planner",
             "Activation": "Activation results", "Reports": "One-page reports", "Industries": "By industry"}
# page title, and a one-line plain description (None = the page draws its own heading)
PAGE_INFO = {
    "Dashboard": None, "Team profile": None, "Athlete profile": None,
    "News": ("News and alerts", ""),
    "Ask RISE": ("Ask RISE", ""),
    "Teams": ("All teams", "Every team on record, with where it plays and when it started."),
    "Arenas": ("Arenas", "Where each team plays, who owns the building, and any naming partner."),
    "Fan interest": ("Fan interest", ""),
    "Estimates": ("Fan interest estimates", ""),
    "Athletes": ("All athletes", "Players on record, with their team and public follower counts."),
    "Athlete deals": ("Athlete deals", "Brand deals for individual players. A blank value means the price was not disclosed."),
    "Athlete value": ("Athlete value", ""),
    "Events": ("Major events and bids", ""),
    "Trust": ("How much to trust RISE", ""),
    "Renewal pack": ("Sponsor renewal pack", ""),
    "Whitespace": ("Category whitespace", ""),
    "Transactions": ("Ownership deals", ""),
    "Multiples": ("Revenue multiples", ""),
    "Valuations": ("Team valuations", "What Sportico and Forbes say each team is worth, by year."),
    "Valuation gaps": ("Valuation gaps", "Where Sportico and Forbes disagree about the same team in the same year."),
    "Owners": ("Owners", "Who owns each team, their stake where it is public, and what else they own."),
    "Owner map": ("Owner and investor map", ""),
    "Expansion": ("Expansion tracker", ""),
    "Deals": ("Team and league deals", ""),
    "Industries": ("Deals by industry", ""),
    "Price checker": ("Deal price checker", ""),
    "Activation": ("Activation results", "What a sponsor did with a deal and how it was measured."),
    "Planner": ("Activation planner", ""),
    "Brand fit": ("Brand fit score", ""),
    "Find sponsors": ("Find sponsors", "Brands worth approaching for a team or an athlete, built only from deals already on record."),
    "Who to follow": ("Influencers", "Creators, shows and athletes a brand could work with for a women's sports social campaign."),
    "Campaign results": ("Campaign results", "What leagues, teams, athletes and brands did, and the results they published."),
    "Reports": ("One-page reports", ""),
    "Add or edit data": ("Add or edit data", ""),
    "Install update": ("Install update", ""),
    "Sources": ("Sources", "Every link RISE cites."),
    "Data checks": ("Data checks", "A health check on the data: labels, rejected rows and missing sources."),
}


def _blank_page():
    """Pages are drawn by the code below, based on which one is selected."""


SECTIONS = {sec: st.Page(_blank_page, title=sec, url_path=re.sub(r"[^a-z]+", "-", sec.lower()).strip("-"),
                         default=(sec == "Home")) for sec in NAV}


def goto(page: str) -> None:
    """Jump to a page (use as a button's on_click)."""
    st.session_state["_goto"] = page


_goto = st.session_state.pop("_goto", None)
if _goto in SECTION_OF:
    st.session_state[f"sub_{SECTION_OF[_goto]}"] = _goto
    st.switch_page(SECTIONS[SECTION_OF[_goto]])

# The RISE. wordmark in Playfair Display, stored as shapes so it shows even offline.
# To use your own artwork (for example the crest), save it as logos/RISE.png or logos/RISE.svg next to app.py.
_LOGO = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 -30 2508 768" width="98" height="30"><g fill="#e2b354" transform="translate(0,708) scale(1,-1)"><path transform="translate(0,0)" d="M42 708Q63 707 97.0 706.0Q131 705 164 705Q211 705 254.0 706.0Q297 707 315 707Q396 707 449.5 684.0Q503 661 529.5 621.5Q556 582 556 533Q556 503 544.0 469.0Q532 435 502.5 405.0Q473 375 422.0 355.5Q371 336 293 336H197V356H283Q354 356 391.5 378.5Q429 401 442.5 438.5Q456 476 456 522Q456 601 418.5 644.5Q381 688 290 688Q244 688 230.0 671.0Q216 654 216 602V106Q216 70 222.0 52.0Q228 34 245.5 28.0Q263 22 297 20V0Q274 2 239.5 2.5Q205 3 170 3Q131 3 97.0 2.5Q63 2 42 0V20Q76 22 93.5 28.0Q111 34 117.0 52.0Q123 70 123 106V602Q123 639 117.0 656.5Q111 674 93.5 680.5Q76 687 42 688ZM201 353Q255 351 286.0 348.5Q317 346 336.5 344.0Q356 342 374 339Q441 328 470.5 298.5Q500 269 514 207L539 105Q549 61 559.5 41.5Q570 22 592 23Q609 24 620.5 34.0Q632 44 645 61L660 50Q639 19 616.5 2.5Q594 -14 553 -14Q516 -14 488.0 8.0Q460 30 446 94L424 194Q415 237 403.5 268.5Q392 300 371.5 318.0Q351 336 311 336H203Z"/><path transform="translate(678,0)" d="M297 708V688Q263 687 245.5 680.5Q228 674 222.0 656.5Q216 639 216 602V106Q216 70 222.0 52.0Q228 34 245.5 28.0Q263 22 297 20V0Q274 2 239.5 2.5Q205 3 170 3Q131 3 97.0 2.5Q63 2 42 0V20Q76 22 93.5 28.0Q111 34 117.0 52.0Q123 70 123 106V602Q123 639 117.0 656.5Q111 674 93.5 680.5Q76 687 42 688V708Q63 707 97.0 706.0Q131 705 170 705Q205 705 239.5 706.0Q274 707 297 708Z"/><path transform="translate(1047,0)" d="M256 719Q306 719 332.0 707.5Q358 696 378 682Q390 675 397.5 671.5Q405 668 412 668Q422 668 426.5 679.0Q431 690 434 712H457Q456 695 454.5 671.5Q453 648 452.5 609.5Q452 571 452 508H429Q426 556 408.0 600.0Q390 644 355.5 672.0Q321 700 265 700Q212 700 177.5 668.0Q143 636 143 584Q143 539 166.0 508.5Q189 478 227.5 453.5Q266 429 311 401Q363 369 403.5 337.5Q444 306 467.5 268.0Q491 230 491 176Q491 112 462.0 70.0Q433 28 385.0 7.0Q337 -14 279 -14Q226 -14 195.0 -2.0Q164 10 142 23Q120 37 108 37Q98 37 93.5 26.0Q89 15 86 -7H63Q65 14 65.5 42.5Q66 71 66.5 117.0Q67 163 67 233H90Q94 173 112.5 121.0Q131 69 169.5 37.5Q208 6 272 6Q305 6 334.5 19.5Q364 33 383.0 62.5Q402 92 402 139Q402 180 382.5 210.5Q363 241 328.0 267.5Q293 294 246 322Q199 351 158.0 381.0Q117 411 92.5 450.5Q68 490 68 546Q68 605 94.5 643.5Q121 682 164.0 700.5Q207 719 256 719Z"/><path transform="translate(1617,0)" d="M541 708Q537 673 535.5 640.0Q534 607 534 590Q534 572 535.0 555.5Q536 539 537 528H514Q508 587 497.0 621.5Q486 656 459.5 670.5Q433 685 380 685H297Q263 685 245.5 679.5Q228 674 222.0 656.5Q216 639 216 602V106Q216 70 222.0 52.0Q228 34 245.5 28.5Q263 23 297 23H370Q433 23 465.5 40.0Q498 57 512.5 95.5Q527 134 534 200H557Q554 173 554 128Q554 109 555.5 73.5Q557 38 561 0Q510 2 446.0 2.5Q382 3 332 3Q310 3 275.5 3.0Q241 3 201.0 2.5Q161 2 120.0 1.5Q79 1 42 0V20Q76 22 93.5 28.0Q111 34 117.0 52.0Q123 70 123 106V602Q123 639 117.0 656.5Q111 674 93.5 680.5Q76 687 42 688V708Q79 707 120.0 706.5Q161 706 201.0 705.5Q241 705 275.5 705.0Q310 705 332 705Q378 705 436.5 705.5Q495 706 541 708ZM369 366Q369 366 369.0 356.0Q369 346 369 346H186Q186 346 186.0 356.0Q186 366 186 366ZM398 498Q394 441 394.5 411.0Q395 381 395 356Q395 331 396.0 301.0Q397 271 401 214H378Q374 246 368.5 276.5Q363 307 344.5 326.5Q326 346 282 346V366Q315 366 332.5 379.5Q350 393 358.0 414.0Q366 435 369.0 457.5Q372 480 375 498Z"/><path transform="translate(2256,0)" d="M126 114Q152 114 171.0 95.0Q190 76 190 50Q190 24 171.0 5.0Q152 -14 126 -14Q100 -14 81.0 5.0Q62 24 62 50Q62 76 81.0 95.0Q100 114 126 114Z"/></g></svg>')
try:
    _own = next((p for p in (Path(__file__).parent / "logos" / n for n in ("RISE.svg", "RISE.png", "rise.svg", "rise.png")) if p.exists()), None)
    st.logo(str(_own) if _own else _LOGO)
except Exception:  # noqa: BLE001
    pass
try:        # menu across the top, like a data terminal
    _nav = st.navigation([SECTIONS[sec] for sec in NAV], position="top")
except TypeError:   # very old Streamlit: fall back to the side menu
    _nav = st.navigation({grp: [SECTIONS[sec] for sec in secs] for grp, secs in MENU.items()}, expanded=True)
SECTION = _nav.title

# ---- top bar: brand and search
def _on_search():
    picked = st.session_state.get("global_search")
    st.session_state["global_search"] = None
    if not picked:
        return
    _kind, _name = picked.split(" · ", 1)
    if _kind == "Team":
        st.session_state["_team_target"] = _name
        goto("Team profile")
    elif _kind == "Athlete":
        st.session_state["_athlete_target"] = _name
        goto("Athlete profile")
    else:
        goto("Owner map")


search_options = ([f"Team · {n}" for n in sorted(data["teams"]["name"].dropna())]
                  + [f"Athlete · {n}" for n in sorted(data["athletes"]["name"].dropna())]
                  + [f"Owner · {n}" for n in sorted(set(data["owners"]["owner_or_group"].dropna()))])
tb2, tb3, tb4 = st.columns([6, 1, 1], vertical_alignment="center")
if WEB_LIMITED:
    tb2.markdown(f'<div class="rise-explain" style="margin:0"><b>Public snapshot · Last updated {WEB_LAST_UPDATED}.</b> '
                 'Summary figures only. Every number carries a label and a link to its source.</div>', unsafe_allow_html=True)
else:
    tb2.container(key="searchbar").selectbox("Search", search_options, index=None, key="global_search", on_change=_on_search,
                  placeholder="Search for a team, athlete or owner", label_visibility="collapsed")

if IS_WEB:
    st.caption(f"Public page · Last updated {WEB_LAST_UPDATED} · view only: nothing typed here is saved.")

# ---- tabs for the pages inside this section
if len(NAV[SECTION]) > 1:
    if st.session_state.get(f"sub_{SECTION}") not in NAV[SECTION]:
        st.session_state[f"sub_{SECTION}"] = NAV[SECTION][0]
    with st.container(key="subnav"):
        PAGE = st.radio("Pages in this section", NAV[SECTION], horizontal=True, key=f"sub_{SECTION}",
                        format_func=lambda n: TAB_LABEL.get(n, n), label_visibility="collapsed")
else:
    PAGE = NAV[SECTION][0]

if WEB_LIMITED:
    team_sel, label_sel, industry_sel, date_range, league_deals, examples = [], [], [], None, True, True
else:
    with tb3.popover("Filters", use_container_width=True):
        team_sel = st.multiselect("Team", sorted(teams_df["name"].dropna().unique()))
        label_sel = st.multiselect("Label", list(LABELS))
        industry_sel = st.multiselect("Industry (deals)", list(INDUSTRIES), format_func=cap)
        use_dates = st.checkbox("Filter by as-of date")
        date_range = None
        if use_dates:
            dr = st.date_input("As-of date range", value=(date(2020, 1, 1), date.today()))
            if isinstance(dr, tuple) and len(dr) == 2:
                date_range = dr
        league_deals = st.checkbox("Include league-wide deals when filtering by team", value=True)
        examples = st.checkbox("Show EXAMPLE rows", value=True)
        st.checkbox("Show every column in tables", key="show_all_columns", help="Adds ids and dates back to the tables.")
        st.caption("✅ Confirmed · 📰 Reported · ⚠️ ESTIMATE")
if not IS_WEB and tb4.button("Reload", width="stretch", help="Rebuild from the CSV files in the data folder"):
    _report = load_all()
    read_table.clear()
    st.toast("Reloaded. No rejected rows." if _report.ok else
             f"Reloaded with {len(_report.rejected)} rejected row(s). See Data checks.")
    st.rerun()

filters = {"teams": team_sel, "labels": label_sel, "industries": industry_sel, "date_range": date_range,
           "league_deals": league_deals, "examples": examples}

view = {n: apply_filters(df, n, filters, teams_df, data["athletes"]) for n, df in data.items()}
# child tables follow their parent's filter
for child, key, parent in [("athlete_deals", "athlete_id", "athletes"),
                           ("athlete_cited_values", "athlete_id", "athletes"),
                           ("athlete_city_ties", "athlete_id", "athletes")]:
    if not view[child].empty:
        view[child] = view[child][view[child][key].isin(view[parent]["id"])]
# activation metrics follow the deals filter
view["activation_metrics"] = view["activation_metrics"][
    view["activation_metrics"]["deal_id"].isin(view["deals"]["id"])
] if not view["activation_metrics"].empty else view["activation_metrics"]

_info = PAGE_INFO.get(PAGE)
if _info:
    st.markdown(f'<div class="rise-title">{_info[0]}</div>' + (f'<div class="rise-sub">{_info[1]}</div>' if _info[1] else
                '<div style="height:.6rem"></div>'), unsafe_allow_html=True)
if examples and any(df["id"].astype(str).str.upper().str.startswith("EX-").any() for df in data.values() if not df.empty):
    st.markdown('<div class="rise-note">Showing fictional EXAMPLE rows (ids starting with EX-). Remove them on the '
                '<b>Add or edit data</b> page, or hide them under Filters.</div>', unsafe_allow_html=True)

# ---------------------------------------------------------------- valuation gaps
# ---------------------------------------------------------------- fan interest
if PAGE == "Activation":
    act = view["activation_metrics"].copy()
    if not act.empty:
        deals_names = data["deals"].set_index("id")["partner"]
        act.insert(act.columns.get_loc("deal_id") + 1, "partner", act["deal_id"].map(deals_names))
    show(act, "activation")
    st.caption("Blank result / renew_decision = not known yet.")

if PAGE == "Sources":
    src = data["sources"]
    if not examples and not src.empty:
        src = src[~src["id"].astype(str).str.upper().str.startswith("EX-")]
    show(src, "sources")

# ---------------------------------------------------------------- data checks
if PAGE == "Data checks":
    st.subheader("Rows by label")
    counts = []
    for n, df in data.items():
        if "label" in df and not df.empty:
            for lab, k in df["label"].value_counts().items():
                counts.append({"table": n, "label": LABEL_BADGE.get(lab, lab), "rows": k})
    if counts:
        listing(pd.DataFrame(counts), key="t4")
    st.subheader("Rejected rows from the last load")
    if REJECTS_PATH.exists():
        rej = pd.read_csv(REJECTS_PATH)
        if rej.empty:
            st.success("No rejected rows.")
        else:
            st.error(f"{len(rej)} row(s) were rejected and are NOT in the terminal. Fix them in the CSVs and reload.")
            listing(rej, key="t5")
    used = set()
    for n, df in data.items():
        if "source_url" in df:
            used |= set(df["source_url"].dropna())
    registered = set(data["sources"]["url"].dropna()) if not data["sources"].empty else set()
    missing = sorted(used - registered)
    st.subheader("Source links not yet in the sources table")
    if missing:
        st.caption("Optional: add these to data/sources.csv with publisher, date and type.")
        st.dataframe(pd.DataFrame({"source_url": missing}), hide_index=True,
                     column_config={"source_url": st.column_config.LinkColumn()})
    else:
        st.success("Every source link is registered.")


    with st.expander("Admin: refresh fan-interest data by hand"):
        st.markdown(f"Pulls the latest daily views for {len(load_wiki_titles())} Wikipedia articles "
                    "(listed in `data/wikipedia_titles.csv`). Takes about a minute.")
        st.caption("Wikimedia asks automated tools to say who is asking. Type an email or website for RISE; "
                   "it is sent only to Wikimedia with these requests.")
        wc1, wc2 = st.columns([2, 1])
        contact = wc1.text_input("Contact (email or website)", key="wiki_contact")
        days_back = wc2.selectbox("How far back", [30, 90, 180, 365], index=0, format_func=lambda d: f"{d} days")
        if st.button("Update pageviews now"):
            if not contact.strip():
                st.warning("Please type a contact first.")
            else:
                bar = st.progress(0.0)
                try:
                    _end = date.today() - timedelta(days=1)
                    save_wiki_contact(contact.strip())
                    res = update_pageviews(_end - timedelta(days=days_back - 1), _end, contact.strip(),
                                           progress=lambda i, n, e: bar.progress(i / max(n, 1), text=e))
                    load_all()
                    read_table.clear()
                    bar.empty()
                    st.success(f"Added {res['added']:,} new daily counts and refreshed {res['updated']:,}.")
                    if res["missing"]:
                        st.info("No data found for: " + ", ".join(res["missing"]))
                except Exception as e:  # noqa: BLE001
                    st.error(f"Could not reach Wikimedia: {e}")

# ---------------------------------------------------------------- athletes
def add_athlete_name(df: pd.DataFrame, athletes: pd.DataFrame) -> pd.DataFrame:
    if df.empty or "athlete_id" not in df:
        return df
    out = df.copy()
    out.insert(out.columns.get_loc("athlete_id") + 1, "athlete",
               out["athlete_id"].map(athletes.set_index("id")["name"]))
    return out




# ---------------------------------------------------------------- athlete value (ESTIMATE ranges only)
# ---------------------------------------------------------------- industries
# ---------------------------------------------------------------- activation planner
def _open_athlete_early(name: str) -> None:
    st.session_state["_athlete_target"] = name
    goto("Athlete profile")


def _html_table(headers: list, rows: list) -> str:
    """A compact table. headers: [(text, is_number)], rows: lists of cell text. First column is the name."""
    th = "".join(f'<th class="{"num" if num else ""}">{h}</th>' for h, num in headers)
    body = ""
    for r in rows:
        body += "<tr>" + "".join(
            f'<td class="{"name" if i == 0 else ("num" if headers[i][1] else "")}">{c}</td>' for i, c in enumerate(r)) + "</tr>"
    return f'<table class="rise-table"><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table>'.replace("$", "&#36;")


if PAGE == "Planner":
    st.caption("Builds a suggested plan only from data recorded in RISE (public sources). It never invents partners, "
               "athletes or events, and blanks stay blank. Relevance ranking, not a valuation. Not financial advice.")

    pt = {n: view[n] for n in ("athletes", "athlete_city_ties", "athlete_deals", "local_partners", "events")}
    pt["teams"] = data["teams"]
    cities = set()
    for n in ("local_partners", "athlete_city_ties", "events"):
        if not pt[n].empty:
            cities |= set(pt[n]["city"].dropna().str.strip())
    if not pt["teams"].empty:
        cities |= set(pt["teams"]["city"].dropna().str.strip())

    if not cities:
        st.info("No cities yet. Add rows to local_partners, athlete_city_ties or events.")
    else:
        c1, c2, c3, c4 = st.columns(4)
        # markets with partners or events on file come first; athlete hometowns with nothing else come after
        _covered = set()
        for n in ("local_partners", "events"):
            if not pt[n].empty:
                _covered |= set(pt[n]["city"].dropna().str.strip())
        city_list = sorted(c for c in cities if c in _covered) + sorted(c for c in cities if c not in _covered)
        _counts = pt["local_partners"]["city"].str.strip().value_counts() if not pt["local_partners"].empty else pd.Series(dtype=int)
        _default = _counts.index[0] if len(_counts) and _counts.index[0] in city_list else city_list[0]
        city = c1.selectbox("City", city_list, index=city_list.index(_default))
        goal = c2.selectbox("Goal", GOALS)
        industry = c3.selectbox("Industry", INDUSTRIES, format_func=cap)
        ev_df = pt["events"]
        city_events = ev_df[ev_df["city"].str.strip().str.lower() == city.lower()] if not ev_df.empty else ev_df
        ev_options = {"(none)": None}
        for _, e in city_events.sort_values("date").iterrows():
            ev_options[f"{e['date']} · {e['name']}"] = e["id"]
        ev_label = c4.selectbox("Event (optional)", list(ev_options))
        plan = build_plan(city, goal, industry, ev_options[ev_label], pt)

        none_yet = "Nothing recorded for this city yet. Add rows under Data, Add or edit data."
        _upc = int(plan.events["why"].str.contains("upcoming").sum()) if not plan.events.empty else 0

        # ---- summary and downloads
        with st.container(key="panel_plan_summary"):
            sm = st.columns([1, 1, 1, 1.5])
            sm[0].markdown(f'<div class="rise-bigs" style="border:none"><div style="border:none;padding:0"><div class="n">{len(plan.athletes)}</div>'
                           '<div class="l">Athletes with a tie</div></div></div>', unsafe_allow_html=True)
            sm[1].markdown(f'<div class="rise-bigs" style="border:none"><div style="border:none;padding:0"><div class="n" style="color:#ede5e0">{len(plan.partners)}</div>'
                           '<div class="l">Local partners</div></div></div>', unsafe_allow_html=True)
            sm[2].markdown(f'<div class="rise-bigs" style="border:none"><div style="border:none;padding:0"><div class="n" style="color:#ede5e0">{_upc}</div>'
                           '<div class="l">Upcoming events</div></div></div>', unsafe_allow_html=True)
            with sm[3]:
                safe = city.lower().replace(" ", "-")
                try:
                    _plan_pdf = to_pdf(plan)
                except ValueError:
                    _plan_pdf = b""
                st.download_button("Download brief (PDF)", _plan_pdf, file_name=f"rise-brief-{safe}-{goal.replace(' ', '-')}.pdf",
                                   mime="application/pdf", width="stretch", key="plan_pdf", disabled=not _plan_pdf)
                st.download_button("Download brief (text)", to_markdown(plan), file_name=f"rise-brief-{safe}-{goal.replace(' ', '-')}.md",
                                   mime="text/markdown", width="stretch", key="plan_md")
        st.markdown(f'<div class="rise-sub" style="margin:.2rem 0 .6rem">Plan for a <b>{cap(industry)}</b> brand that wants <b>{goal}</b> in <b>{city}</b>'
                    + (f', built around <b>{plan.event["name"]}</b>' if plan.event else "") + ".</div>", unsafe_allow_html=True)

        t_ath, t_par, t_evt, t_trend, t_chk = st.tabs([f"Athletes ({len(plan.athletes)})", f"Local partners ({len(plan.partners)})",
                                                       f"Events ({len(plan.events)})", "Trends", "Measurement tool"])

        def _pill(text: str, gold: bool = False) -> str:
            style = ' style="background:#e2b354;color:#2b3750"' if gold else ""
            return f'<span class="rise-pill"{style}>{text}</span>'

        def _why_pills(why: str) -> str:
            out = []
            for piece in why.split("; "):
                low = piece.lower()
                if "open category" in low:
                    out.append(_pill(f"Open for {industry}", gold=True))
                elif "existing" in low and "deal" in low:
                    brands = piece[piece.find("(", piece.find("deal(s)") + 6) + 1: piece.find(")", piece.find("deal(s)") + 8)] if "deal(s) (" in piece else ""
                    out.append(_pill(f"Already has a {industry} deal" + (f": {brands}" if brands else "")))
                elif "no brand deals" in low:
                    out.append(_pill("No deals on record"))
                elif "plays for a team" in low or low.startswith("current team"):
                    out.append(_pill("Plays here now"))
                elif low.startswith("hometown"):
                    out.append(_pill("Hometown"))
                elif low.startswith("college"):
                    out.append(_pill("College"))
                elif low.startswith("past team"):
                    out.append(_pill("Played here before"))
            return " ".join(dict.fromkeys(out))

        with t_ath:
            if plan.athletes.empty:
                st.info(none_yet)
            else:
                st.caption("Ranked by how strong the tie to the city is, plus any deals already in this industry. A ranking, not a value. "
                           "Gold means the athlete has no deal in this industry yet.")
                _ath_team = data["athletes"].set_index("id")["team_id"]
                show_all = len(plan.athletes) <= 9 or st.toggle(f"Show all {len(plan.athletes)}", key="plan_all_ath")
                rows = list((plan.athletes if show_all else plan.athletes.head(9)).iterrows())
                for k in range(0, len(rows), 3):
                    for col, (_, r) in zip(st.columns(3), rows[k:k + 3]):
                        links = " · ".join(f'<a href="{u}" target="_blank">source {n + 1}</a>' for n, u in enumerate(str(r["sources"]).split()[:2]))
                        with col.container(border=True):
                            st.markdown(
                                f'<div style="display:flex;gap:.7rem;align-items:center">{avatar(r["athlete"], _ath_team.get(r["athlete_id"]), 42)}'
                                f'<div style="font-weight:700;color:#ede5e0;font-size:1rem">{r["athlete"]}</div></div>'
                                f'<div style="margin-top:.55rem;line-height:1.9">{_why_pills(r["why"])}</div>'
                                f'<div style="font-size:.76rem;color:#b9d1f0;margin-top:.4rem">{r["labels"]} · {links}</div>', unsafe_allow_html=True)
                            st.button("Open profile", key=f"plan_ath_{r['athlete_id']}", on_click=_open_athlete_early, args=(r["athlete"],), width="stretch")

        with t_par:
            if plan.partners.empty:
                st.info(none_yet)
            else:
                types = list(dict.fromkeys(plan.partners["type"]))
                counts = plan.partners["type"].value_counts()
                st.caption(f"Types that suit the {goal} goal are listed first. Websites are public pages only.")
                ptype = st.radio("Type", types, horizontal=True, key="plan_ptype", label_visibility="collapsed",
                                 format_func=lambda t: f"{cap(t)} ({counts[t]})")
                grp = plan.partners[plan.partners["type"] == ptype]
                with st.container(key="panel_plan_partners"):
                    st.markdown(_html_table(
                        [("Name", False), ("What they do", False), ("Label", False), ("Links", False)],
                        [[r["name"], cap(r["focus_area"]) if isinstance(r["focus_area"], str) else "",
                          label_tier(r),
                          " · ".join(x for x in (f'<a href="{r["source_url"]}" target="_blank">source</a>',
                                                 f'<a href="{r["contact_url"]}" target="_blank">website</a>'
                                                 if isinstance(r["contact_url"], str) and r["contact_url"] else "") if x)]
                         for _, r in grp.iterrows()]), unsafe_allow_html=True)

        with t_evt:
            if plan.events.empty:
                st.info(none_yet)
            else:
                ev_rows = []
                for _, r in plan.events.iterrows():
                    when = _pill("Selected", gold=True) if "selected event" in r["why"] else (_pill("Upcoming") if "upcoming" in r["why"]
                                                                                             else '<span style="color:#b9d1f0;font-size:.78rem">Past</span>')
                    ev_rows.append([f'<a href="{r["source_url"]}" target="_blank">{r["name"]}</a>', r["date"], cap(r["type"]),
                                    r["venue"] if isinstance(r["venue"], str) else "", when])
                with st.container(key="panel_plan_events"):
                    st.markdown(_html_table([("Event", False), ("Date", False), ("Type", False), ("Venue", False), ("", True)], ev_rows),
                                unsafe_allow_html=True)

        with t_trend:
            tr = view["trends"]
            if tr.empty:
                st.info("No trends on record yet.")
            else:
                explain("What is working in women's sports marketing right now, each backed by a published figure or example. "
                        "Use these as starting ideas for the plan above; they are not specific to this city.")
                cats = [c for c in ("content", "athletes", "live events", "community", "retail & product", "media", "measurement") if c in set(tr["category"])]
                tc = st.radio("Topic", ["All"] + cats, horizontal=True, key="plan_trend_cat", format_func=cap, label_visibility="collapsed")
                sub = tr if tc == "All" else tr[tr["category"] == tc]
                st.markdown('<div class="rise-items">' + "".join(
                    f'<div class="rise-item"><div class="t">{r["trend"]}</div>'
                    + (f'<div class="p"><span class="rise-pill">{r["category"]}</span></div>' if isinstance(r["category"], str) else "")
                    + (f'<div class="w">{r["what_it_means"]}</div>' if isinstance(r["what_it_means"], str) else "")
                    + f'<div class="f"><span class="k">Evidence</span><br>{r["evidence"]}</div>'
                    + (f'<div class="w"><b style="color:#edca85">Try it:</b> {r["how_to_use_it"]}</div>' if isinstance(r["how_to_use_it"], str) else "")
                    + f'<div class="m">{label_tier(r)} · <a href="{r["source_url"]}" target="_blank">source</a></div></div>'
                    for _, r in sub.iterrows()).replace("$", "&#36;") + "</div>", unsafe_allow_html=True)

        with t_chk:
            explain("<b>Measurement tool.</b> Type in what the campaign cost and what it produced. RISE works out the cost of each result and tells you "
                    "whether you hit the target you set. Leave a box at 0 if you did not track it.")
            m1, m2, m3 = st.columns(3)
            spend = m1.number_input("Total spend ($)", min_value=0.0, step=1000.0, key="mt_spend")
            impressions = m2.number_input("Impressions", min_value=0.0, step=10000.0, key="mt_imp")
            engagements = m3.number_input("Engagements (likes, comments, shares)", min_value=0.0, step=1000.0, key="mt_eng")
            m4, m5, m6 = st.columns(3)
            signups = m4.number_input("Sign-ups or leads", min_value=0.0, step=10.0, key="mt_sign")
            sales = m5.number_input("Sales from the campaign ($)", min_value=0.0, step=1000.0, key="mt_sales")
            attendance = m6.number_input("People reached in person", min_value=0.0, step=50.0, key="mt_att")
            results = []
            if spend and impressions:
                results.append(("Cost per 1,000 impressions", f"${spend / impressions * 1000:,.2f}", "What it cost to be seen a thousand times."))
            if spend and engagements:
                results.append(("Cost per engagement", f"${spend / engagements:,.2f}", "What each like, comment or share cost."))
            if impressions and engagements:
                results.append(("Engagement rate", f"{engagements / impressions:.2%}", "The share of views that turned into an action."))
            if spend and signups:
                results.append(("Cost per sign-up", f"${spend / signups:,.2f}", "What each new lead cost."))
            if spend and sales:
                results.append(("Return on spend", f"{sales / spend:,.2f}x", "Sales dollars for every dollar spent. Above 1x means it paid for itself."))
            if spend and attendance:
                results.append(("Cost per person in the room", f"${spend / attendance:,.2f}", "What each in-person contact cost."))
            if results:
                metric_row(results)
                tg1, tg2 = st.columns([1.4, 2])
                which = tg1.selectbox("Check against a target", [r_[0] for r_ in results], key="mt_which")
                target = tg2.number_input("Your target for it (a number; for a rate type the percent, e.g. 2.5)", min_value=0.0, step=0.5, key="mt_target")
                if target:
                    val = {"Cost per 1,000 impressions": spend / impressions * 1000 if impressions else None, "Cost per engagement": spend / engagements if engagements else None,
                           "Engagement rate": engagements / impressions * 100 if impressions else None, "Cost per sign-up": spend / signups if signups else None,
                           "Return on spend": sales / spend if spend else None, "Cost per person in the room": spend / attendance if attendance else None}[which]
                    lower_is_better = which.startswith("Cost")
                    hit = val <= target if lower_is_better else val >= target
                    (st.success if hit else st.warning)(
                        f"{which}: you got {val:,.2f} against a target of {target:,.2f}. "
                        + ("Target met. This supports renewing." if hit else "Target missed. Look at what to change before renewing."))
                _out = "\n".join([f"# Campaign results: {cap(industry)} brand, {goal}, {city}", ""] + [f"- {a_}: {b_} ({c_})" for a_, b_, c_ in results]
                                 + ["", "For information only. Not financial, investment, or legal advice."])
                st.download_button("Download these results", _out, file_name="rise-campaign-results.md", key="mt_dl")
            else:
                st.caption("Enter the spend and at least one result to see the numbers.")
            with st.expander(f"What to track for a {goal} campaign"):
                st.markdown(_html_table([("Measure", False), ("How to track it", False), ("When to renew or drop", False)],
                                        [[cap(r["metric"]), r["how_to_track"], r["renew_drop_rule"]] for _, r in plan.checklist.iterrows()]),
                            unsafe_allow_html=True)


# ---------------------------------------------------------------- athlete value: trend over time
# ---------------------------------------------------------------- deal price checker
if PAGE == "Price checker":
    st.caption("Shows comparable deals already in RISE that have a cited value, and their range. It never invents "
               "a price: with no comparables, the result is empty. Not a recommended price.")
    all_deals = combined_deals(view["deals"], view["athlete_deals"], data["teams"], data["athletes"])
    p1, p2, p3, p4 = st.columns(4)
    pc_kind = p1.selectbox("Deal kind", ["(any)", "team / league deal", "athlete deal"], key="pc_kind")
    pc_ind = p2.selectbox("Industry", ["(any)"] + list(INDUSTRIES), key="pc_ind", format_func=cap)
    type_opts = sorted(all_deals["deal_type"].dropna().unique()) if not all_deals.empty else []
    pc_type = p3.selectbox("Deal type", ["(any)"] + type_opts, key="pc_type")
    pc_value = p4.number_input("Proposed value (USD, optional)", min_value=0.0, value=0.0, step=10000.0, key="pc_val")

    comps = find_comparables(all_deals, None if pc_kind == "(any)" else pc_kind,
                             None if pc_ind == "(any)" else pc_ind, None if pc_type == "(any)" else pc_type)
    summary = range_summary(comps)
    if summary is None:
        st.info("No comparable deals with a cited value match these filters. Nothing to show. "
                "Widen the filters, or add sourced deals with a disclosed value.")
    else:
        m1, m2, m3 = st.columns(3)
        m1.metric("Comparable deals", summary["count"])
        m2.metric("Comparable range", f"${summary['low']:,.0f} – ${summary['high']:,.0f}")
        m3.metric("Middle half (needs 4+)", "—" if summary["mid_low"] is None
                  else f"${summary['mid_low']:,.0f} – ${summary['mid_high']:,.0f}")
        if summary["count"] < 3:
            st.warning(f"Only {summary['count']} comparable deal(s). Treat this range as thin evidence.")
        if pc_value > 0:
            st.markdown(f"Your proposed **\\${pc_value:,.0f}** is **{position(pc_value, summary)}**.")
        st.caption("Deals differ in length, rights and markets, so compare the terms, not just the totals. "
                   "Values are as cited and are not adjusted or annualized.")
        cshow = comps.copy()
        cshow["label"] = cshow["label"].map(LABEL_BADGE).fillna(cshow["label"])
        listing(cshow, key="t13")
    undisclosed = all_deals[all_deals["value_usd"].isna()] if not all_deals.empty else all_deals
    if len(undisclosed):
        st.caption(f"{len(undisclosed)} deal(s) in RISE have no disclosed value and are never used as comparables.")


# ---------------------------------------------------------------- brand fit score
# ---------------------------------------------------------------- owner and investor map
# ---------------------------------------------------------------- expansion tracker
# ---------------------------------------------------------------- news and alerts
if PAGE == "News":
    st.caption("Headlines from official feeds and public news feeds, plus items added by hand. "
               "RISE stores the headline, date and link, never the article text.")
    g1, g2 = st.columns([1.2, 3], vertical_alignment="center")
    use_google = False      # Google News feeds are for personal, non-commercial use, so RISE does not pull them
    if g1.button("Get latest news", type="primary", width="stretch", disabled=not news_is_stale(3),
                 help="RISE checks the feeds at most once every 3 hours."):
        with st.spinner("Checking the news feeds..."):
            nrep = fetch_news(data["teams"]["name"].tolist(), data["athletes"]["name"].tolist(), include_optional=use_google)
            mark_fetched()
            load_all()
            read_table.clear()
        failed = [e["feed"] for e in nrep.per_feed if e["error"]]
        st.session_state["news_msg"] = (f"Added {nrep.added} new headline(s) from {len(nrep.per_feed) - len(failed)} feed(s)."
                                        + (f" {len(failed)} feed(s) could not be reached: {', '.join(failed)}." if failed else ""))
        st.rerun()
    if st.session_state.get("news_msg"):
        st.success(st.session_state.pop("news_msg"))
    _lf = news_last_fetch()
    st.caption("RISE checks the allowed feeds by itself when it starts, then at most every 3 hours while you use it. "
               + (f"Last checked: {_lf.strftime('%b %d, %I:%M %p')}." if _lf else "Not checked yet."))

    news = view["news_items"]
    if not IS_WEB:
        with st.expander("Add a story by hand", expanded=bool(st.session_state.get("quick"))):
            st.caption("Paste the link and the headline. RISE fills in the tags, names and any dollar figure in the headline; "
                       "you check them and save. Use this for any outlet RISE is not allowed to collect from automatically.")
            q1, q2, q3 = st.columns([2, 3, 1])
            q_url = q1.text_input("Link", key="quick_url", placeholder="https://...")
            q_head = q2.text_input("Headline", key="quick_head")
            q_date = q3.date_input("Date published", value=date.today(), key="quick_date")
            if st.button("Fill it in for me", key="quick_go"):
                if not q_url.strip().lower().startswith("http") or not q_head.strip():
                    st.error("Paste both a link (starting with http) and the headline.")
                elif (news["source_url"] == q_url.strip()).any():
                    st.warning("That link is already in RISE.")
                else:
                    one = news_tape(pd.DataFrame([{"date": q_date.isoformat(), "headline": q_head.strip(), "source_url": q_url.strip()}])).iloc[0]
                    st.session_state["quick"] = {"url": q_url.strip(), "headline": q_head.strip(), "date": q_date.isoformat(),
                                                 "tags": list(one["tags"]), "teams": list(one["teams"]), "athletes": list(one["athletes"]),
                                                 "brands": list(one["brands"]), "leagues": list(one["leagues"]),
                                                 "amount": one["amount"] if pd.notna(one["amount"]) else None,
                                                 "why": one["why"], "tier": one["tier"]}
            qk = st.session_state.get("quick")
            if qk:
                k = hashlib.sha1(qk["url"].encode()).hexdigest()[:10]
                st.markdown(f"**Check what RISE read from the headline** · source kind: {qk['tier']}")
                named = qk["teams"] + qk["athletes"] + qk["leagues"]
                st.caption("Teams, athletes and leagues named: " + (", ".join(named) if named else "none found in the headline"))
                c1, c2 = st.columns(2)
                all_tags = [f"{g}: {t}" for g, ts in TAPE_TAGS.items() for t in ts]
                q_tags = c1.multiselect("Tags", all_tags, default=qk["tags"], key=f"quick_tags_{k}")
                q_comp = c2.text_input("Companies named (separate with ;)", value="; ".join(qk["brands"]), key=f"quick_comp_{k}")
                q_amt = c1.text_input("Dollar figure published in the story (plain number; leave blank if none)",
                                      value=(f"{qk['amount']:.0f}" if qk["amount"] else ""), key=f"quick_amt_{k}",
                                      help="Only a figure the story actually prints. Never an estimate.")
                q_why = c2.text_input("Why it matters to investors", value=qk["why"], key=f"quick_why_{k}")
                s1, s2 = st.columns([1, 5])
                if s1.button("Save story", type="primary", key=f"quick_save_{k}"):
                    _, find_entity = build_matcher(data["teams"]["name"].tolist(), data["athletes"]["name"].tolist())
                    etype, entity = find_entity(qk["headline"])
                    row = {"id": "N-" + k, "date": qk["date"], "headline": qk["headline"], "category": categorize(qk["headline"]),
                           "entity_type": etype, "entity": entity, "summary": "", "image_url": "",
                           "tags": "; ".join(q_tags), "companies": q_comp.strip(), "amount_usd": q_amt.strip().replace(",", "").replace("$", ""),
                           "why_it_matters": q_why.strip() if q_why.strip() != qk["why"] else "",
                           "as_of_date": date.today().isoformat(), "source_url": qk["url"], "source_date": qk["date"],
                           "label": "Confirmed" if qk["tier"] == "Official" else "Reported", "note": "Added by hand."}
                    clean, errs = validate_row(TABLES["news_items"], row, {})
                    if errs:
                        st.error("Not saved: " + "; ".join(errs))
                    else:
                        npath = DATA_DIR / "news_items.csv"
                        old = pd.read_csv(npath, dtype=str, keep_default_na=False, encoding="utf-8-sig").reindex(
                            columns=TABLES["news_items"].all_columns, fill_value="")
                        pd.concat([old, pd.DataFrame([row])], ignore_index=True).to_csv(npath, index=False)
                        load_all()
                        read_table.clear()
                        st.session_state.pop("quick", None)
                        st.session_state["news_msg"] = "Story saved. It is now on the tape."
                        st.rerun()
                if s2.button("Cancel", key=f"quick_cancel_{k}"):
                    st.session_state.pop("quick", None)
                    st.rerun()

    if news.empty:
        st.info("No news yet. Click Get latest news.")
    else:
        tape = news_tape(news)
        explain("The news tape. Every headline is tagged by what it is about, who is named in it and any dollar figure printed "
                "in the headline, with one line on why it matters to investors. RISE reads only the headline, never the article. "
                "<b>Official</b> means a press release or filing; <b>News</b> means a news outlet reported it.")
        mode = st.radio("View", ["All news", "Biggest money moves this week"], horizontal=True, key="news_view",
                        label_visibility="collapsed")
        if mode == "Biggest money moves this week":
            moves = money_moves(tape, date.today(), 7)
            window = "the last 7 days"
            if moves.empty:
                moves = money_moves(tape, date.today(), 30)
                window = "the last 30 days (nothing with a dollar figure in the last 7)"
            if moves.empty:
                st.info("No business headline in the last 30 days printed a dollar figure.")
            else:
                st.caption(f"Business headlines from {window} that print a dollar figure, largest first. "
                           "The figure is the one in the headline; open the source to check what it covers.")
                rows_html = ""
                for i, (_, n) in enumerate(moves.head(15).iterrows(), 1):
                    who = ", ".join(n["teams"] + n["athletes"] + n["brands"] + [l for l in n["leagues"] if not n["teams"]])
                    also = f' · also reported by {int(n["also"])} other outlet(s)' if n["also"] else ""
                    rows_html += (f'<div class="rise-move"><div class="n">{i}</div><div class="a">{tape_usd(n["amount"])}</div>'
                                  f'<div><a class="h" href="{n["source_url"]}" target="_blank">{_html.escape(_html.unescape(n["headline"]))}</a>'
                                  f'<div class="w">{n["why"]}</div>'
                                  f'<div class="m">{n["date"]} · {n["publisher"]} · {n["tier"]}{also}'
                                  + (f' · {who}' if who else "") + '</div></div></div>')
                st.markdown(f'<div class="rise-panel">{rows_html}</div>'.replace("$", "&#36;"), unsafe_allow_html=True)
        else:
            f1, f2, f3, f4 = st.columns([1.5, 1.3, 1.3, 1.4])
            cat_sel = f1.multiselect("Category", TAPE_GROUPS, key="news_cat")
            team_sel = f2.multiselect("Team", sorted({t for ts in tape["teams"] for t in ts}), key="news_team")
            brand_sel = f3.multiselect("Brand", sorted({b for bs in tape["brands"] for b in bs}), key="news_brand")
            d_min, d_max = date.fromisoformat(tape["date"].min()), date.fromisoformat(tape["date"].max())
            d_sel = f4.date_input("Dates", value=(max(d_min, d_max - timedelta(days=90)), d_max), min_value=d_min, max_value=d_max, key="news_dates")
            g1, g2, g3, g4 = st.columns([1.5, 1.3, 1.3, 1.4], vertical_alignment="bottom")
            q_news = g1.text_input("Search headlines", key="news_q", placeholder="e.g. Fever, jersey patch, Nike")
            tag_opts = sorted({t for ts in tape["tags"] for t in ts if not cat_sel or t.split(": ")[0] in cat_sel})
            tag_sel = g2.multiselect("Tag", tag_opts, key="news_tag", format_func=lambda t: t.split(": ")[1])
            tier_sel = g3.multiselect("Source", sorted(tape["tier"].unique()), key="news_tier")
            biz_only = g4.checkbox("Business only", value=True, key="news_biz",
                                   help="Hides game stories and chatter that carry no business tag.")
            feed = tape
            if isinstance(d_sel, tuple) and len(d_sel) == 2:
                feed = feed[(feed["date"] >= d_sel[0].isoformat()) & (feed["date"] <= d_sel[1].isoformat())]
            if biz_only:
                feed = feed[feed["business"]]
            if cat_sel:
                feed = feed[feed["groups"].map(lambda g: any(c in g for c in cat_sel))]
            if tag_sel:
                feed = feed[feed["tags"].map(lambda ts: any(t in ts for t in tag_sel))]
            if team_sel:
                feed = feed[feed["teams"].map(lambda ts: any(t in ts for t in team_sel))]
            if brand_sel:
                feed = feed[feed["brands"].map(lambda bs: any(b in bs for b in brand_sel))]
            if tier_sel:
                feed = feed[feed["tier"].isin(tier_sel)]
            if q_news:
                feed = feed[feed["headline"].str.contains(q_news, case=False, regex=False)]
            st.caption(f"{len(feed)} headline(s) shown · {len(tape)} in total · newest {tape['date'].max()}")
            PER_PAGE = 20
            pages_n = max(1, -(-len(feed) // PER_PAGE))
            page_no = st.number_input("Page", 1, pages_n, 1, key="news_page") if pages_n > 1 else 1
            if feed.empty:
                st.info("No headlines match. Try turning off Business only, widening the dates or clearing the filters.")
            else:
                tape_cards(feed.sort_values("date", ascending=False).iloc[(page_no - 1) * PER_PAGE: page_no * PER_PAGE])
    with st.expander("Posts from X (Twitter)"):
        n_x = len(load_x_accounts())
        st.markdown(f"RISE follows **{n_x}** accounts (listed in `data/x_accounts.csv`) and keeps only the ones X "
                    "reports as verified. It uses X's official paid API; it never scrapes.")
        st.caption(f"Cost: X charges per post read (about \\$0.005 each at the time of writing; check X's pricing page). "
                   f"One pull reads up to 10 posts per account, so roughly \\${n_x * 10 * 0.005:,.2f} or less per pull. "
                   "This connection has not been tested against a live key yet.")
        if x_token():
            st.success("X key saved on this computer.")
            b1, b2 = st.columns(2)
            if b1.button("Get posts from X"):
                xr = fetch_x_posts(data["teams"]["name"].tolist(), data["athletes"]["name"].tolist())
                load_all()
                read_table.clear()
                st.success(f"Added {xr['added']} post(s).")
                if xr["skipped_unverified"]:
                    st.info("Skipped (not verified): " + ", ".join(xr["skipped_unverified"]))
                for err in xr["errors"]:
                    st.warning(err)
            if b2.button("Remove the key from this computer"):
                x_forget()
                st.rerun()
        else:
            st.markdown("**To switch it on:** 1) Go to developer.x.com, sign in, create a project and add credit. "
                        "2) Copy the **Bearer Token**. 3) Paste it below. It is saved only on this computer "
                        "(never in an update, a report, or a chat).")
            with st.form("x_key_form", clear_on_submit=True):
                key_in = st.text_input("X Bearer Token", type="password")
                if st.form_submit_button("Save key") and key_in.strip():
                    x_save(key_in)
                    st.rerun()

    with st.expander("Where the news comes from"):
        _feeds = pd.DataFrame(load_feeds())
        _on = _feeds[_feeds["enabled"].str.lower() == "yes"]
        st.markdown(f"RISE reads **{len(_on)}** public feeds: official releases and news outlets. It takes the headline, date, "
                    "link and source name only, never the article text, and never anything behind a paywall or login. Every "
                    f"headline is credited and links back to the publisher. The other **{len(_feeds) - len(_on)}** are **hand entry "
                    "only**, because their terms or robots.txt forbid automatic collection.")
        listing(_feeds.assign(status=_feeds["enabled"].map(lambda e: "On" if str(e).lower() == "yes" else "Off"))
                [["name", "status", "terms", "note"]], key="t20")
        st.caption("RISE checks each site's robots.txt before every pull and checks the feeds at most once every 3 hours. The list lives in data/news_feeds.csv.")

    st.markdown("#### What changed since")
    since = st.date_input("Show everything dated on or after", value=date.today() - timedelta(days=30), key="since")
    st.caption("A row counts as changed when its as-of date, source date or news date is on or after this day. "
               "This uses the dates in the data; it is not an edit history.")
    changed = changed_since({k: v for k, v in view.items()}, since)
    if not changed:
        st.info(f"Nothing in RISE is dated on or after {since.isoformat()}.")
    else:
        listing(pd.DataFrame([{"table": k, "rows changed": len(v)} for k, v in changed.items()]), key="t21")
        for tname, cdf in changed.items():
            with st.expander(f"{tname}: {len(cdf)} row(s)"):
                show(cdf, f"changed_{tname}")


# ---------------------------------------------------------------- Ask RISE
if PAGE == "Ask RISE":
    st.caption("Answers only from the RISE database, with sources. If the data isn't there, it says so. "
               "It never answers from outside knowledge and never gives a single \"worth\" number for an athlete.")
    import os as _os
    st.caption("AI model: " + ("key found, but no model is plugged in yet (see rise/ask.py)" if _os.environ.get("RISE_LLM_API_KEY")
                               else "not connected. Answers come from simple matching on names and topics."))
    q_text = st.text_input("Your question", placeholder="Who owns the Example City Comets?   ·   What deals does Example Player A have?",
                           key="ask_q")
    if q_text:
        try:
            ask_assump = load_assumptions()
        except Exception:  # noqa: BLE001
            ask_assump = None
        with sqlite3.connect(DB_PATH) as conn:
            ask_inputs = pd.read_sql_query("SELECT * FROM athlete_value_inputs", conn)
        ans = ask_rise(q_text, view, ask_assump, ask_inputs[ask_inputs["athlete_id"].isin(view["athletes"]["id"])])
        st.markdown(ans.text.replace("$", "\\$"))
        got = {k: v for k, v in ans.understood.items() if v}
        if got:
            st.caption("Understood: " + " · ".join(f"{k}: {', '.join(v)}" for k, v in got.items()))
        for title, df in ans.sections:
            st.markdown(f"**{title}**")
            if "source_url" in df.columns:
                show(df, f"ask_{title}")
            else:
                listing(df, key="t22")
                st.caption("Sources for each input are on the Athletes, Athlete deals and Fan interest tabs.")
    else:
        st.markdown("Try: *Who owns the Example City Comets?* · *What is Example Player A worth?* · "
                    "*What's the expansion status in Sample Town?* · *Which finance deals are on record?*")


# ---------------------------------------------------------------- report export
# ---------------------------------------------------------------- dashboard
def _chips(*items) -> str:
    return "".join(f'<span class="rise-chip">{i}</span>' for i in items if i not in (None, "") and not pd.isna(i))


def _profile_head(name: str, *chips, mark: str = "") -> None:
    st.markdown(f'<div class="rise-head" style="display:flex;gap:1.1rem;align-items:center">{mark}'
                f'<div><div class="name">{name}</div>{_chips(*chips)}</div></div>', unsafe_allow_html=True)


def _short_usd(v) -> str:
    v = float(v)
    for size, unit in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(v) >= size:
            return f"${v / size:,.1f}".rstrip("0").rstrip(".") + unit
    return f"${v:,.0f}"


def _range_text(lo, hi) -> str:
    return "—" if lo is None or pd.isna(lo) else f"{_short_usd(lo)} – {_short_usd(hi)}"


def _panel(key: str, title: str, note: str = ""):
    box = st.container(key=f"panel_{key}")
    box.markdown(f'<div class="rise-panel-t">{title}<small>{note}</small></div>', unsafe_allow_html=True)
    return box


def _count(n, word: str) -> str:
    n = int(n)
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def _value_text(lo, hi) -> str:
    return _short_usd(lo) if lo == hi else f"{_short_usd(lo)} – {_short_usd(hi)}"


def _ticker(label: str, items: list, seconds: int) -> str:
    """A strip that scrolls sideways. The items are written twice so the loop has no gap."""
    if not items:
        return ""
    half = "<span>" + "".join(f'<span class="it">{x}</span>' for x in items) + "</span>"
    return (f'<div class="rise-tick"><div class="rise-tick-label"><span class="rise-live"></span>{label}</div>'
            f'<div class="rise-tick-view"><div class="rise-tick-track" style="animation-duration:{seconds}s">{half}'
            f'<span aria-hidden="true">{half[6:-7]}</span></div></div></div>').replace("$", "&#36;")


def _live_strips() -> None:
    """Tickers for the home page. Re-reads the data every 2 minutes and checks the news feeds every 15."""
    try:
        if IS_WEB:
            raise RuntimeError("the web page shows the data it was published with")
        with sqlite3.connect(DB_PATH) as conn:
            _tn = pd.read_sql_query("SELECT name FROM teams", conn)["name"].tolist()
            _an = pd.read_sql_query("SELECT name FROM athletes", conn)["name"].tolist()
        start_news_fetch(_tn, _an)      # runs in the background, at most every 3 hours
        if news_ready():
            load_all()
            read_table.clear()
            st.session_state["_fresh_news"] = True
            st.rerun()                  # redraw the whole page, not just this strip, so every headline list is fresh
    except Exception as _e:  # noqa: BLE001  (offline must never break the page)
        if type(_e).__name__ in ("RerunException", "StopException"):
            raise
        pass
    try:
        start_views_update()            # fetches missing days in the background, at most every 6 hours
        start_images_update()           # looks up team and athlete pictures once, in the background
        if views_ready():
            load_all()
            read_table.clear()
            st.rerun()
    except Exception as _e:  # noqa: BLE001
        if type(_e).__name__ in ("RerunException", "StopException"):
            raise
        pass
    with sqlite3.connect(DB_PATH) as conn:
        news = pd.read_sql_query("SELECT headline, date, category, source_url FROM news_items WHERE category != 'other' "
                                 "AND id NOT LIKE 'EX-%' ORDER BY date DESC LIMIT 14", conn)
        vals = pd.read_sql_query("SELECT team_id, MIN(value_usd) lo, MAX(value_usd) hi FROM valuations WHERE value_usd IS NOT NULL "
                                 "AND year = (SELECT MAX(year) FROM valuations WHERE value_usd IS NOT NULL) GROUP BY team_id "
                                 "ORDER BY hi DESC", conn)
        pv = pd.read_sql_query("SELECT entity, date, value FROM fan_interest WHERE metric = 'wikipedia_pageviews'", conn)
    market = [f'<b>{style_for(r["team_id"])[0]}</b>{_value_text(r["lo"], r["hi"])}' for _, r in vals.iterrows()]
    if not pv.empty:
        pv["date"] = pd.to_datetime(pv["date"])
        last = pv["date"].max()
        rec = pv[pv["date"] > last - pd.Timedelta(days=30)].groupby("entity")["value"].mean()
        pri = pv[(pv["date"] <= last - pd.Timedelta(days=30)) & (pv["date"] > last - pd.Timedelta(days=60))].groupby("entity")["value"].mean()
        for name, v in rec.sort_values(ascending=False).head(10).items():
            ch = (v / pri[name] - 1) * 100 if name in pri and pri[name] else None
            arrow = "" if ch is None else (f' <span class="{"rise-up" if ch >= 0 else "rise-down"}">{"▲" if ch >= 0 else "▼"} {abs(ch):.0f}%</span>')
            market.append(f'<b>{name}</b>{v:,.0f} views a day{arrow}')
    headlines = [f'<a href="{n["source_url"]}" target="_blank">{n["headline"]}</a><span class="meta">{n["date"]} · {cap(n["category"])}</span>'
                 for _, n in news.iterrows()]
    st.markdown(_ticker("MARKET", market, max(40, 5 * len(market))) + _ticker("NEWS", headlines, max(60, 9 * len(headlines))),
                unsafe_allow_html=True)
    checked = news_last_fetch()
    if IS_WEB:
        st.caption("Shared demo: showing the data it was published with. Hover over a strip to pause it.")
        return
    st.caption(f"Live. News feeds last checked at {checked.strftime('%H:%M') if checked else 'not yet'}, and again every 5 minutes while this page is open. "
               "Fan views are fetched automatically each day, because Wikipedia publishes one count per day. Team values change when "
               "Sportico or Forbes publish. Hover over a strip to pause it.")


def _live_fans() -> None:
    """Home panel: the 20 most looked-up teams and athletes, scrolling. Re-reads the data every 2 minutes."""
    with sqlite3.connect(DB_PATH) as conn:
        pv = pd.read_sql_query("SELECT entity, date, value FROM fan_interest WHERE metric = 'wikipedia_pageviews'", conn)
    box = st.container(key="panel_fans")
    if pv.empty:
        box.markdown('<div class="rise-panel-t">Who fans are looking up<small>Wikipedia views</small></div>', unsafe_allow_html=True)
        box.caption("No pageviews yet. Pull them under Teams, Fan interest.")
        return
    pv["date"] = pd.to_datetime(pv["date"])
    last = pv["date"].max()
    day = pv[pv["date"] == last].set_index("entity")["value"]
    rec = pv[pv["date"] > last - pd.Timedelta(days=30)].groupby("entity")["value"].mean()
    pri = pv[(pv["date"] <= last - pd.Timedelta(days=30)) & (pv["date"] > last - pd.Timedelta(days=60))].groupby("entity")["value"].mean()
    rows = ""
    for name, v in rec.sort_values(ascending=False).head(20).items():
        ch = (v / pri[name] - 1) * 100 if name in pri and pri[name] else None
        arrow = "" if ch is None else f'<span class="{"rise-up" if ch >= 0 else "rise-down"}">{"▲" if ch >= 0 else "▼"} {abs(ch):.0f}%</span>'
        latest = f"{day[name]:,.0f}" if name in day else ""
        rows += f'<div class="rise-vrow"><span class="nm">{name}</span><span>{latest}</span><span>{v:,.0f}</span><span>{arrow}</span></div>'
    box.markdown(
        f'<div class="rise-panel-t">Who fans are looking up<small><span class="rise-live" style="display:inline-block;background:#e2b354;'
        f'margin-right:.4rem"></span>Wikipedia views</small></div>'
        f'<div class="rise-vrow head"><span class="nm">Name</span><span>{last.strftime("%b %d").replace(" 0", " ")}</span><span>30-day avg</span><span>Change</span></div>'
        f'<div class="rise-vview"><div class="rise-vtrack"><div>{rows}</div><div aria-hidden="true">{rows}</div></div></div>',
        unsafe_allow_html=True)
    box.caption(f"Latest day on record: {last.date()}. Wikipedia publishes one count per day, so RISE fetches each new day automatically. "
                "Change compares the last 30 days with the 30 before. Hover to pause.")
    box.button("View fan interest", on_click=goto, args=("Fan interest",), key="fans_more")


try:
    _live_fans = st.fragment(run_every=60)(_live_fans)
    _live_strips = st.fragment(run_every=60)(_live_strips)
except Exception:  # noqa: BLE001  (older Streamlit: the strips still show, they just refresh when the page does)
    pass


if PAGE == "Dashboard":
    _live_strips()
    _all = combined_deals(view["deals"], view["athlete_deals"], data["teams"], data["athletes"])
    _disc = _all["value_usd"].dropna() if not _all.empty else pd.Series(dtype=float)
    _news = view["news_items"]
    _asof = pd.to_datetime(_news["date"], errors="coerce").max() if not _news.empty else None
    _eyebrow = "WNBA" + (f" · {_asof.strftime('%d %B %Y').lstrip('0')}" if _asof is not None and pd.notna(_asof) else "")

    hero, bigs = st.columns([1.25, 1], gap="large", vertical_alignment="bottom")
    hero.markdown(f'<div class="rise-eyebrow">{_eyebrow}</div><div class="rise-hero">Women\'s sports,<br>measured.</div>'
                  '<div class="rise-sub" style="margin-top:.8rem">Teams, athletes, owners and deals in one place. '
                  'Every number links to its source and is marked Confirmed, Reported or ESTIMATE.</div>', unsafe_allow_html=True)
    bigs.markdown(
        '<div class="rise-bigs">'
        f'<div><div class="n">{"none" if _disc.empty else _short_usd(_disc.sum())}</div><div class="l">Disclosed deal value</div></div>'
        f'<div><div class="n">{len(_all)}</div><div class="l">Deals tracked</div></div>'
        f'<div><div class="n">{len(view["teams"])}</div><div class="l">Teams</div></div>'
        f'<div><div class="n">{len(view["athletes"])}</div><div class="l">Athletes</div></div>'
        '</div>'.replace("$", "&#36;"), unsafe_allow_html=True)

    q = st.columns(4)
    for col, (title, target) in zip(q, [("Look up a team", "Team profile"), ("Look up an athlete", "Athlete profile"),
                                        ("Find sponsors", "Find sponsors"), ("Plan a campaign", "Planner")]):
        col.button(title, key=f"start_{target}", on_click=goto, args=(target,), width="stretch")

    left, right = st.columns([1.5, 1], gap="medium")
    with left:
        _v = view["valuations"].dropna(subset=["value_usd"]) if not view["valuations"].empty else view["valuations"]
        with _panel("vals", "Team valuations", f"{int(_v['year'].max())} · Sportico and Forbes" if not _v.empty else ""):
            if _v.empty:
                st.caption("No valuations on record.")
            else:
                _yr = int(_v["year"].max())
                _g = _v[_v["year"] == _yr].groupby("team_id")["value_usd"].agg(["min", "max"]).sort_values("max", ascending=False).head(8)
                _tn = data["teams"].set_index("id")["name"]
                st.markdown(_html_table(
                    [("Team", False), ("Low", True), ("High", True), ("Gap", True), ("", True)],
                    [[f'{badge(t, _tn.get(t, t), 26)}&nbsp; {_tn.get(t, t)}', _short_usd(r["min"]), _short_usd(r["max"]),
                      "none" if r["max"] == r["min"] else _short_usd(r["max"] - r["min"]),
                      '<span class="rise-pill">Reported</span>'] for t, r in _g.iterrows()]), unsafe_allow_html=True)
                st.button("View all valuations", on_click=goto, args=("Valuations",))
        with _panel("deals", "Latest deals", f"{len(_all)} on record"):
            if _all.empty:
                st.caption("No deals yet. Add them under Data.")
            else:
                _rows = []
                for _, d in _all.sort_values("start_date", ascending=False, na_position="last").head(7).iterrows():
                    _rows.append([f'<a href="{d["source_url"]}" target="_blank">{d["partner"]}</a>', d["counterparty"],
                                  f'<span class="rise-pill">{d["industry"]}</span>',
                                  "Not disclosed" if pd.isna(d["value_usd"]) else _short_usd(d["value_usd"])])
                st.markdown(_html_table([("Brand", False), ("With", False), ("Industry", False), ("Value", True)], _rows),
                            unsafe_allow_html=True)
                st.button("View all deals", on_click=goto, args=("Deals",))
    with right:
        with _panel("ind", "Deals by industry", f"{len(_all)} deals"):
            if _all.empty:
                st.caption("No deals yet.")
            else:
                _bi = _all.groupby("industry").size().sort_values(ascending=False).head(7)
                st.markdown("".join(
                    f'<div class="rise-bar"><div>{ind}</div><div class="track"><div class="fill" style="width:{n / _bi.max() * 100:.0f}%"></div></div>'
                    f'<div style="text-align:right">{n}</div></div>' for ind, n in _bi.items()), unsafe_allow_html=True)
                st.button("View by industry", on_click=goto, args=("Industries",))
        _live_fans()


# ---------------------------------------------------------------- visual list pages (cards and charts, table on request)
VIOLET, LIME, DIM = "#e2b354", "#b9d1f0", "#5a6c93"


def _as_table(df: pd.DataFrame, key: str, label: str = "") -> None:
    """No spreadsheet on the page: offer the raw rows as a download instead."""
    export_button(df, key)


def _open_team(name: str) -> None:
    st.session_state["_team_target"] = name
    goto("Team profile")


def _open_athlete(name: str) -> None:
    st.session_state["_athlete_target"] = name
    goto("Athlete profile")


def _hbar(df: pd.DataFrame, x: str, y: str, title: str, color: str = VIOLET, money: bool = False, height=None):
    """A sorted horizontal bar chart with the value written at the end of each bar."""
    df = df.assign(_lbl=df[x].map(lambda v: "" if pd.isna(v) else (_short_usd(v) if money else f"{v:,.0f}")))
    xaxis = alt.Axis(format="$~s", tickCount=5, labelExpr="replace(datum.label, 'G', 'B')") if money else alt.Axis(format=",.0f", tickCount=5, tickMinStep=1)
    base = alt.Chart(df).encode(y=alt.Y(f"{y}:N", sort="-x", title=None,
                                        axis=alt.Axis(labelLimit=220, labelExpr="upper(slice(datum.label, 0, 1)) + slice(datum.label, 1)")),
                                x=alt.X(f"{x}:Q", title=None, axis=xaxis),
                                tooltip=[alt.Tooltip(f"{y}:N", title=title), alt.Tooltip(f"{x}:Q", format="$,.0f" if money else ",.0f")])
    bars = base.mark_bar(color=color, cornerRadiusEnd=3)
    labels = base.mark_text(align="left", dx=5, color="#ede5e0", fontSize=11).encode(text="_lbl:N")
    return (bars + labels).properties(height=height or max(140, 26 * len(df)))


def _latest_values(vals: pd.DataFrame) -> pd.DataFrame:
    """Per team: lowest and highest published value in the latest year on record."""
    v = vals.dropna(subset=["value_usd"]) if not vals.empty else vals
    if v.empty:
        return pd.DataFrame(columns=["team_id", "low", "high", "year"])
    yr = int(v["year"].max())
    g = v[v["year"] == yr].groupby("team_id")["value_usd"].agg(low="min", high="max").reset_index()
    g["year"] = yr
    return g


if PAGE == "Teams":
    tv = view["teams"]
    if tv.empty:
        st.info("No teams match the current filters.")
    else:
        lv = _latest_values(view["valuations"]).set_index("team_id")
        n_own = view["owners"].groupby("team_id").size() if not view["owners"].empty else pd.Series(dtype=int)
        n_deal = view["deals"].groupby("team_id").size() if not view["deals"].empty else pd.Series(dtype=int)
        n_ath = view["athletes"].groupby("team_id").size() if not view["athletes"].empty else pd.Series(dtype=int)
        arena = view["arenas"].set_index("team_id")["arena_name"] if not view["arenas"].empty else pd.Series(dtype=str)
        order = st.radio("Sort by", ["Published value", "Name", "Newest team"], horizontal=True)
        tt = tv.assign(_v=tv["id"].map(lv["high"]) if len(lv) else None)
        tt = (tt.sort_values("_v", ascending=False, na_position="last") if order == "Published value"
              else tt.sort_values("name") if order == "Name" else tt.sort_values("start_year", ascending=False))
        rows = list(tt.iterrows())
        for i in range(0, len(rows), 3):
            for col, (_, t) in zip(st.columns(3), rows[i:i + 3]):
                tid = t["id"]
                val = _value_text(lv.loc[tid, "low"], lv.loc[tid, "high"]) if tid in lv.index else "No published value"
                since = "" if pd.isna(t["start_year"]) else f" · since {int(t['start_year'])}"
                with col.container(border=True):
                    st.markdown(
                        f'<div style="display:flex;gap:.8rem;align-items:center">{badge(tid, t["name"], 52)}'
                        f'<div><div style="font-family:Montserrat,sans-serif;font-weight:700;font-size:1.1rem;color:#ede5e0">{t["name"]}</div>'
                        f'<div style="color:#b9d1f0;font-size:.8rem">{t["city"]}{since}</div></div></div>'
                        f'<div style="font-family:Montserrat,sans-serif;font-weight:700;font-size:1.5rem;color:#e2b354;margin-top:.7rem">{val}</div>'
                        f'<div style="color:#b9d1f0;font-size:.72rem;letter-spacing:.08em;text-transform:uppercase;font-weight:600">'
                        f'Published value{", " + str(int(lv.loc[tid, "year"])) if tid in lv.index else ""}</div>'
                        f'<div style="color:#dfe3ea;font-size:.85rem;margin-top:.6rem">{_count(n_own.get(tid, 0), "owner")} · '
                        f'{_count(n_deal.get(tid, 0), "team deal")} · {_count(n_ath.get(tid, 0), "athlete")}</div>'
                        f'<div style="color:#b9d1f0;font-size:.8rem">{arena.get(tid, "") or ""}</div>'.replace("$", "&#36;"),
                        unsafe_allow_html=True)
                    st.button("Open profile", key=f"open_team_{tid}", on_click=_open_team, args=(t["name"],), width="stretch")
        _as_table(tv, "teams")

if PAGE == "Owners":
    ow = add_team_name(view["owners"], teams_df)
    if ow.empty:
        st.info("No owners match the current filters.")
    else:
        has_other = ow["other_holdings"].fillna("").astype(str).str.strip().ne("")
        m = st.columns(3)
        m[0].metric("Owners and investors", ow["owner_or_group"].nunique())
        m[1].metric("Teams covered", ow["team_id"].nunique())
        m[2].metric("Also own something else", int(ow[has_other]["owner_or_group"].nunique()),
                    help="Owners with other sports or business holdings on record.")
        per = ow.groupby("team").size().reset_index(name="owners")
        st.markdown("#### Owners and investors on record, by team")
        st.altair_chart(_hbar(per, "owners", "team", "Team"), width="stretch")
        st.markdown("#### Who owns each team")
        cards = ""
        for (tid, tname), g in ow.groupby(["team_id", "team"], sort=True):
            body = (f'<div style="display:flex;gap:.7rem;align-items:center;margin-bottom:.4rem">{badge(tid, tname, 38)}'
                    f'<div style="font-family:Playfair Display,serif;font-weight:600;font-size:1.2rem;color:#ede5e0">{tname}</div></div>')
            for _, o in g.iterrows():
                bits = " · ".join(str(x) for x in (o["role"], o["stake_note"]) if isinstance(x, str) and x.strip())
                other = (f'<div class="meta">Also holds: {o["other_holdings"]}</div>'
                         if isinstance(o["other_holdings"], str) and o["other_holdings"].strip() else "")
                body += (f'<div class="rise-row"><a href="{o["source_url"]}" target="_blank">{o["owner_or_group"]}</a>'
                         f'<div class="meta">{bits} {label_tier(o)}</div>{other}</div>')
            cards += f'<div class="rise-item" style="break-inside:avoid;margin-bottom:.8rem">{body}</div>'
        st.markdown(f'<div style="column-count:2;column-gap:.9rem">{cards}</div>'.replace("$", "&#36;"), unsafe_allow_html=True)
        _as_table(ow, "owners")

if PAGE == "Valuations":
    vv = add_team_name(view["valuations"], teams_df)
    vv = vv.dropna(subset=["value_usd"]) if not vv.empty else vv
    if vv.empty:
        st.info("No valuations match the current filters.")
    else:
        lv = _latest_values(vv)
        lv["team"] = lv["team_id"].map(teams_df.set_index("id")["name"])
        yr = int(lv["year"].iloc[0])
        top = lv.sort_values("high", ascending=False).iloc[0]
        m = st.columns(4)
        m[0].metric(f"Highest published value, {yr}", _short_usd(top["high"]), help=top["team"])
        m[1].metric(f"Middle team, {yr}", _short_usd(lv["high"].median()), help="Median of each team's highest published value.")
        m[2].metric("Teams with a value", len(lv))
        m[3].metric("Biggest disagreement", _short_usd((lv["high"] - lv["low"]).max()),
                    help="Largest gap between outlets for one team in the latest year.")

        st.markdown(f"#### Published value by team, {yr}")
        st.caption("The gold end of each bar is the spread between the lowest and highest figure published. A thin gold end means the outlets agree.")
        _top = float(lv["high"].max()) or 1
        _html = ""
        for _, r in lv.sort_values("high", ascending=False).iterrows():
            lo_, hi_ = r["low"] / _top * 100, r["high"] / _top * 100
            _html += (f'<div class="rise-rank" style="grid-template-columns:15rem 1fr 10rem 0"><div class="l">{badge(r["team_id"], r["team"], 28)}&nbsp; {r["team"]}</div>'
                      f'<div class="track"><div class="fill" style="width:{lo_:.1f}%;background:#6a7ca3"></div>'
                      f'<div class="fill" style="position:absolute;top:0;left:{lo_:.1f}%;width:{max(hi_ - lo_, .8):.1f}%"></div></div>'
                      f'<div class="v" style="color:#edca85">{_value_text(r["low"], r["high"])}</div><div></div></div>')
        with st.container(key="panel_val_bars"):
            st.markdown(_html.replace("$", "&#36;"), unsafe_allow_html=True)
        c1, c2 = st.columns(2, gap="large")
        with c1:
            st.markdown("#### How values have moved")
            outlet = st.radio("Outlet", sorted(vv["outlet"].unique()), horizontal=True, key="val_outlet")
            one = vv[vv["outlet"] == outlet]
            picks = st.multiselect("Teams", sorted(one["team"].unique()),
                                   default=lv.sort_values("high", ascending=False)["team"].head(6).tolist(), key="val_teams")
            line = one[one["team"].isin(picks)]
            if line.empty or line["year"].nunique() < 2:
                st.caption("Pick teams with at least two years on record for this outlet.")
            else:
                st.altair_chart(alt.Chart(line).mark_line(point=True, strokeWidth=2.5).encode(
                    x=alt.X("year:O", title=None), y=alt.Y("value_usd:Q", title=None, axis=alt.Axis(format="$~s")),
                    color=alt.Color("team:N", title=None, legend=alt.Legend(orient="bottom", columns=2)),
                    tooltip=["team", "year", alt.Tooltip("value_usd:Q", format="$,.0f"), "outlet"]).properties(height=340), width="stretch")
        with c2:
            st.markdown("#### Growth between first and latest year")
            g = one.sort_values("year").groupby("team").agg(first=("value_usd", "first"), last=("value_usd", "last"),
                                                            y0=("year", "first"), y1=("year", "last")).reset_index()
            g = g[(g["y1"] > g["y0"]) & (g["first"] > 0)]
            if g.empty:
                st.caption("Needs at least two years from the same outlet.")
            else:
                g["growth"] = g["last"] / g["first"] - 1
                gb = alt.Chart(g).encode(y=alt.Y("team:N", sort="-x", title=None, axis=alt.Axis(labelLimit=220)),
                                         x=alt.X("growth:Q", title=None, axis=alt.Axis(format="%")),
                                         tooltip=["team", alt.Tooltip("growth:Q", format="+.0%"), "y0", "y1",
                                                  alt.Tooltip("first:Q", format="$,.0f"), alt.Tooltip("last:Q", format="$,.0f")])
                st.altair_chart((gb.mark_bar(color=LIME, cornerRadiusEnd=3)
                                 + gb.mark_text(align="left", dx=5, color="#ede5e0", fontSize=11).encode(text=alt.Text("growth:Q", format="+.0%"))
                                 ).properties(height=max(200, 26 * len(g))), width="stretch")
                st.caption(f"{outlet} only, {int(g['y0'].min())} to {int(g['y1'].max())}. Published estimates, not sale prices.")
        _as_table(vv, "valuations", "Show every valuation as a table")

if PAGE == "Deals":
    dd = add_team_name(view["deals"], teams_df)
    if dd.empty:
        st.info("No deals match the current filters.")
    else:
        dd = dd.assign(who=dd["team"].where(dd["team"].notna(), "League: " + dd["league"].fillna("").astype(str)))
        explain("<b>What these are:</b> brand and sponsorship deals, where a company pays to be associated with the league or a team. "
                "That covers jersey patches, arena naming rights, official-partner deals and TV rights. They are <b>not</b> investments in teams "
                "(ownership stakes are under Owners & value) and not athlete endorsements (those are under Athletes).")
        priced = dd.dropna(subset=["value_usd"])
        m = st.columns(4)
        m[0].metric("Deals on record", len(dd))
        m[1].metric("With a published price", len(priced))
        m[2].metric("Disclosed value", "none" if priced.empty else _short_usd(priced["value_usd"].sum()))
        m[3].metric("Brands", dd["partner"].nunique())
        c1, c2 = st.columns(2, gap="large")
        with c1:
            st.markdown("#### Deals by type")
            st.altair_chart(_hbar(dd.groupby("deal_type").size().reset_index(name="deals"), "deals", "deal_type", "Type"), width="stretch")
        with c2:
            st.markdown("#### Deals by industry")
            st.altair_chart(_hbar(dd.groupby("industry").size().reset_index(name="deals"), "deals", "industry", "Industry", LIME), width="stretch")
        if not priced.empty:
            st.markdown("#### Largest deals with a published price")
            big = priced.assign(deal=priced["partner"] + " × " + priced["who"]).sort_values("value_usd", ascending=False).head(10)
            st.altair_chart(_hbar(big, "value_usd", "deal", "Deal", money=True), width="stretch")
            st.caption("Total reported value of each deal, often over several years. See each source for the term.")
        st.markdown("#### All team and league deals")
        rows = []
        for _, d in dd.sort_values("start_date", ascending=False, na_position="last").iterrows():
            mark = badge(d["team_id"], d["who"], 24) + "&nbsp; " if isinstance(d["team_id"], str) else ""
            rows.append([f'{brand_logo(d["partner"], 28)}&nbsp; <a href="{d["source_url"]}" target="_blank">{d["partner"]}</a>', mark + str(d["who"]), d["deal_type"],
                         f'<span class="rise-pill">{d["industry"]}</span>',
                         d["start_date"] if isinstance(d["start_date"], str) else "",
                         "Not disclosed" if pd.isna(d["value_usd"]) else _short_usd(d["value_usd"])])
        with st.container(key="panel_deals_all"):
            st.markdown(_html_table([("Brand", False), ("With", False), ("Type", False), ("Industry", False), ("Start", False),
                                     ("Value", True)], rows), unsafe_allow_html=True)
        _as_table(dd.drop(columns="who"), "deals", "Show as a table (all columns)")

if PAGE == "Athletes":
    av = add_team_name(view["athletes"], teams_df)
    if av.empty:
        st.info("No athletes match the current filters.")
    else:
        n_deals = view["athlete_deals"].groupby("athlete_id").size() if not view["athlete_deals"].empty else pd.Series(dtype=int)
        av = av.assign(deals=av["id"].map(n_deals).fillna(0).astype(int))
        st.markdown("#### Social following")
        _plat = {"Instagram": "instagram_followers", "TikTok": "tiktok_followers", "X": "x_followers"}
        _fi = data["fan_interest"]
        _soc = _fi[_fi["metric"].isin(list(_plat.values()) + ["total_followers"]) & _fi["entity"].isin(set(av["name"]))] if not _fi.empty else _fi
        _latest_soc = _soc.sort_values("date").groupby(["entity", "metric"]).tail(1) if not _soc.empty else _soc
        _opts = [k_ for k_, m_ in _plat.items() if not _latest_soc.empty and (_latest_soc["metric"] == m_).any()]
        plat = st.radio("Platform", _opts + ["All platforms (as cited)"], horizontal=True, key="ath_plat") if _opts else "All platforms (as cited)"
        c1, c2 = st.columns(2, gap="large")
        with c1:
            if plat in _plat:
                f = _latest_soc[_latest_soc["metric"] == _plat[plat]].sort_values("value", ascending=False).head(12)
                st.altair_chart(_hbar(f.rename(columns={"entity": "name", "value": "followers"}), "followers", "name", "Athlete"), width="stretch")
                st.caption(f"{plat} followers, the most recent figure a published source gives for each athlete. "
                           f"{_count((_latest_soc['metric'] == _plat[plat]).sum(), 'athlete')} have one.")
            else:
                f = av.dropna(subset=["social_followers"]).sort_values("social_followers", ascending=False).head(12)
                st.altair_chart(_hbar(f, "social_followers", "name", "Athlete"), width="stretch")
                st.caption("One combined follower figure per athlete, as cited in each athlete's source.")
        with c2:
            if not _latest_soc.empty and len(_opts) > 1:
                mix = _latest_soc[_latest_soc["metric"].isin(_plat.values())]
                tops = mix.groupby("entity")["value"].sum().sort_values(ascending=False).head(10).index
                mix = mix[mix["entity"].isin(tops)].assign(platform=lambda d: d["metric"].map({v_: k_ for k_, v_ in _plat.items()}))
                st.altair_chart(alt.Chart(mix).mark_bar().encode(
                    y=alt.Y("entity:N", sort=list(tops), title=None, axis=alt.Axis(labelLimit=200)),
                    x=alt.X("value:Q", title=None, axis=alt.Axis(format="~s")),
                    color=alt.Color("platform:N", title=None, scale=alt.Scale(domain=["Instagram", "TikTok", "X"], range=[VIOLET, LIME, "#ede5e0"]),
                                    legend=alt.Legend(orient="bottom")),
                    tooltip=["entity", "platform", alt.Tooltip("value:Q", format=",.0f", title="Followers")]).properties(height=max(240, 34 * len(tops))), width="stretch")
                st.caption("Where each athlete's audience sits, for the ten with the largest published followings.")
            else:
                st.caption("Platform-by-platform figures appear here once more than one platform is on record.")

        tv = view["tv_audiences"]
        if not tv.empty:
            st.markdown("#### Biggest TV audiences")
            explain("TV audiences are published for broadcasts, not for individual players, so this shows the most-watched broadcasts on record "
                    "and which athletes each source says drove the audience.")
            t10 = tv.sort_values("avg_viewers", ascending=False).head(10)
            st.altair_chart(_hbar(t10.assign(event=t10["event"].str.slice(0, 60)), "avg_viewers", "event", "Broadcast"), width="stretch")
            named = tv.dropna(subset=["featured_athletes"])
            counts = pd.Series([n.strip() for s_ in named["featured_athletes"] for n in str(s_).split(";") if n.strip()]).value_counts()
            counts = counts[counts.index.isin(set(av["name"]))]
            if not counts.empty:
                st.markdown("#### Athletes named most often in those broadcasts")
                st.altair_chart(_hbar(counts.head(10).rename_axis("name").reset_index(name="broadcasts"), "broadcasts", "name", "Athlete", LIME), width="stretch")
                st.caption("How many of the broadcasts on record name each athlete as featured. A count of mentions, not viewers per player.")

        st.markdown("#### Most brand deals, and what kind")
        _ad = view["athlete_deals"]
        if _ad.empty:
            st.info("No athlete deals on record.")
        else:
            _nm = data["athletes"].set_index("id")["name"]
            mixd = _ad.assign(athlete=_ad["athlete_id"].map(_nm))
            tops = mixd.groupby("athlete").size().sort_values(ascending=False).head(12).index
            st.altair_chart(alt.Chart(mixd[mixd["athlete"].isin(tops)]).mark_bar().encode(
                y=alt.Y("athlete:N", sort=list(tops), title=None, axis=alt.Axis(labelLimit=200)),
                x=alt.X("count():Q", title="Brand deals on record", axis=alt.Axis(tickMinStep=1, format="d")),
                color=alt.Color("industry:N", title=None, legend=alt.Legend(orient="bottom", columns=5,
                                labelExpr="upper(slice(datum.label, 0, 1)) + slice(datum.label, 1)")),
                tooltip=["athlete", "industry", alt.Tooltip("count():Q", title="Deals")]).properties(height=max(220, 28 * len(tops)) + 60), width="stretch")
            who_d = st.selectbox("See one athlete's deals", list(tops), key="ath_deal_pick")
            st.markdown('<div class="rise-items">' + "".join(
                f'<div class="rise-item"><div class="t"><a href="{d["source_url"]}" target="_blank">{d["brand"]}</a></div>'
                f'<div class="p"><span class="rise-pill">{d["industry"]}</span> <span class="rise-pill">{d["deal_type"]}</span></div></div>'
                for _, d in mixd[mixd["athlete"] == who_d].iterrows()) + "</div>", unsafe_allow_html=True)
        st.markdown("#### All athletes")
        order = st.radio("Sort by", ["Followers", "Brand deals", "Name"], horizontal=True, key="ath_sort")
        av = (av.sort_values("social_followers", ascending=False, na_position="last") if order == "Followers"
              else av.sort_values("deals", ascending=False) if order == "Brand deals" else av.sort_values("name"))
        rows = list(av.iterrows())
        for i in range(0, len(rows), 4):
            for col, (_, a) in zip(st.columns(4), rows[i:i + 4]):
                team = a["team"] if isinstance(a["team"], str) else "No team on record"
                pos = f" · {a['position']}" if isinstance(a["position"], str) and a["position"] else ""
                fol = None if pd.isna(a["social_followers"]) else f"{a['social_followers']:,.0f}"
                fsrc = "" if a.get("followers_from") in (None, "as cited") or pd.isna(a.get("followers_from")) else f" ({a['followers_from']})"
                with col.container(border=True):
                    st.markdown(
                        f'<div style="display:flex;gap:.7rem;align-items:center">{avatar(a["name"], a["team_id"], 46)}'
                        f'<div><div style="font-family:Montserrat,sans-serif;font-weight:700;font-size:1rem;color:#ede5e0;line-height:1.2">{a["name"]}</div>'
                        f'<div style="color:#b9d1f0;font-size:.78rem">{team}{pos}</div></div></div>'
                        f'<div style="display:flex;justify-content:space-between;margin-top:.7rem;font-size:.82rem;color:#dfe3ea">'
                        + (f'<span>Followers{fsrc}<br><b style="color:#ede5e0;font-size:1rem">{fol}</b></span>' if fol else '<span></span>') +
                        f'<span style="text-align:right">Brand deals<br><b style="color:#ede5e0;font-size:1rem">{int(a["deals"])}</b></span></div>',
                        unsafe_allow_html=True)
                    st.button("Open profile", key=f"open_ath_{a['id']}", on_click=_open_athlete, args=(a["name"],), width="stretch")
        st.caption("Salary is only shown where a Reported source gives it; see each profile.")
        _as_table(av.drop(columns="deals"), "athletes")

if PAGE == "Athlete deals":
    ad = add_athlete_name(view["athlete_deals"], data["athletes"])
    if ad.empty:
        st.info("No athlete deals match the current filters.")
    else:
        priced = ad.dropna(subset=["value_usd"])
        m = st.columns(4)
        m[0].metric("Athlete deals on record", len(ad))
        m[1].metric("Brands", ad["brand"].nunique())
        m[2].metric("Athletes with a deal", ad["athlete"].nunique())
        m[3].metric("With a published price", len(priced))
        c1, c2 = st.columns(2, gap="large")
        with c1:
            st.markdown("#### Brands working with the most athletes")
            b = ad.groupby("brand")["athlete"].nunique().reset_index(name="athletes").sort_values("athletes", ascending=False).head(12)
            st.altair_chart(_hbar(b, "athletes", "brand", "Brand"), width="stretch")
        with c2:
            st.markdown("#### Athlete deals by industry")
            st.altair_chart(_hbar(ad.groupby("industry").size().reset_index(name="deals"), "deals", "industry", "Industry", LIME), width="stretch")
        st.markdown("#### Which industries each athlete works with")
        _everyone = st.radio("Show", ["The 15 athletes with the most deals", "Every athlete in RISE"], horizontal=True, key="ad_scope")
        _by = ad.groupby("athlete").size().sort_values(ascending=False)
        if _everyone.startswith("Every"):
            _all_names = sorted(set(view["athletes"]["name"]) - set(_by.index))
            topn = list(_by.index) + _all_names
        else:
            topn = list(_by.head(15).index)
        heat = ad[ad["athlete"].isin(topn)].groupby(["athlete", "industry"]).size().reset_index(name="deals")
        _none = [n for n in topn if n not in set(heat["athlete"])]
        if _none:      # athletes with no deals still get a row, left empty, so the full roster is visible
            heat = pd.concat([heat, pd.DataFrame({"athlete": _none, "industry": heat["industry"].iloc[0] if len(heat) else "other", "deals": 0})])
        st.altair_chart(alt.Chart(heat).mark_rect(cornerRadius=3).encode(
            x=alt.X("industry:N", title=None, axis=alt.Axis(labelAngle=0, orient="top",
                                                          labelExpr="upper(slice(datum.label, 0, 1)) + slice(datum.label, 1)")),
            y=alt.Y("athlete:N", title=None, sort=list(topn), axis=alt.Axis(labelLimit=200)),
            color=alt.condition("datum.deals > 0", alt.Color("deals:Q", title="Deals", scale=alt.Scale(range=["#6a7ca3", "#e2b354"]),
                                                              legend=alt.Legend(tickMinStep=1)), alt.value("#3f4f70")),
            tooltip=["athlete", "industry", "deals"]).properties(height=24 * len(topn) + 40), width="stretch")
        st.caption("These are the WNBA athletes RISE tracks, not every player in the league. Brighter squares mean more deals in that industry; "
                   "a dark row means no deals on record yet.")

        st.markdown("#### Deals for one athlete")
        who = st.selectbox("Athlete", sorted(ad["athlete"].dropna().unique()), key="ad_pick", label_visibility="collapsed")
        deal_cards(ad[ad["athlete"] == who], "brand", key="ad_one")
        _as_table(ad, "athlete_deals", "Show every athlete deal as a table")
    with st.expander("Values cited by media"):
        st.caption("Values published by media outlets, shown exactly as cited. Only off-court or endorsement earnings for the most recent period feed the Athlete value range.")
        show(add_athlete_name(view["athlete_cited_values"], data["athletes"]), "athlete_cited_values")


# ---------------------------------------------------------------- find sponsors
def _views_30d(entity: str):
    """Average daily Wikipedia views over the last 30 days, and the change against the 30 days before."""
    fi = data["fan_interest"]
    pv = fi[(fi["metric"] == "wikipedia_pageviews") & (fi["entity"] == entity)] if not fi.empty else fi
    if pv.empty:
        return None, None
    d = pd.to_datetime(pv["date"])
    last = d.max()
    rec = pv[d > last - pd.Timedelta(days=30)]["value"].mean()
    pri = pv[(d <= last - pd.Timedelta(days=30)) & (d > last - pd.Timedelta(days=60))]["value"].mean()
    return rec, (None if pd.isna(pri) or not pri else (rec / pri - 1) * 100)


if PAGE == "Find sponsors":
    st.caption("Every suggestion is a brand that already has a deal on record somewhere in RISE. Nothing is invented. "
               "RISE cannot see exclusivity clauses or budgets, so treat this as a list of who to research, not who will say yes. "
               "Not financial advice.")
    f1, f2, f3 = st.columns([1, 2, 1.4])
    fs_kind = f1.radio("Looking for sponsors for", ["A team", "An athlete"], key="fs_kind")
    if fs_kind == "A team":
        _names = view["teams"].set_index("name")["id"] if not view["teams"].empty else pd.Series(dtype=str)
    else:
        _names = view["athletes"].set_index("name")["id"] if not view["athletes"].empty else pd.Series(dtype=str)
    if _names.empty:
        st.info("Nothing matches the current filters.")
    else:
        fs_name = f2.selectbox("Who", sorted(_names.index), key=f"fs_name_{fs_kind}")
        fs_ind = f3.selectbox("Only this industry (optional)", ["(any)"] + list(INDUSTRIES), key="fs_ind", format_func=cap)
        fs_id = _names[fs_name]
        res = find_sponsors("team" if fs_kind == "A team" else "athlete", fs_id, data["deals"], data["athlete_deals"],
                            data["teams"], data["athletes"], None if fs_ind == "(any)" else fs_ind, news=data["news_items"])
        pros, cur = res["prospects"], res["current"]

        # ---- what you bring to the table
        st.markdown(f"#### {fs_name}: key numbers to pitch with")
        _v, _ch = _views_30d(fs_name)
        _views_txt = "not on record" if _v is None else f"{_v:,.0f}"
        _ch_txt = None if _ch is None else f"{_ch:+.0f}% vs prior 30 days"
        k = st.columns(5)
        if fs_kind == "A team":
            _lv = _latest_values(data["valuations"]).set_index("team_id")
            _roster = data["athletes"][data["athletes"]["team_id"] == fs_id]
            k[0].metric("Published value" + (f", {int(_lv.loc[fs_id, 'year'])}" if fs_id in _lv.index else ""),
                        _value_text(_lv.loc[fs_id, "low"], _lv.loc[fs_id, "high"]) if fs_id in _lv.index else "not on record")
            k[1].metric("Fan views a day", _views_txt, _ch_txt, help="Average daily Wikipedia views, last 30 days.")
            k[2].metric("Athletes on record", len(_roster))
            k[3].metric("Their combined followers", "not on record" if _roster["social_followers"].dropna().empty
                        else f"{_roster['social_followers'].sum():,.0f}", help="Sum of the public follower counts on record for these athletes.")
        else:
            _a = data["athletes"][data["athletes"]["id"] == fs_id].iloc[0]
            _team = teams_df[teams_df["id"] == _a["team_id"]]["name"]
            k[0].metric("Followers", "not on record" if pd.isna(_a["social_followers"]) else f"{_a['social_followers']:,.0f}")
            k[1].metric("Fan views a day", _views_txt, _ch_txt, help="Average daily Wikipedia views, last 30 days.")
            k[2].metric("Team", _team.iloc[0] if len(_team) else "not on record")
            k[3].metric("Industries covered", len(res["taken_industries"]))
        k[4].metric("Current partners", cur["brand"].nunique() if len(cur) else 0)

        c1, c2 = st.columns(2, gap="large")
        with c1:
            st.markdown("#### Industries with no partner on record")
            st.markdown(" ".join(f'<span class="rise-pill">{i}</span>' for i in res["open_industries"]) or "None. Every industry has a partner.",
                        unsafe_allow_html=True)
        with c2:
            st.markdown("#### Industries already covered")
            st.markdown(" ".join(f'<span class="rise-pill">{i}</span>' for i in res["taken_industries"]) or "None on record yet.",
                        unsafe_allow_html=True)

        if pros.empty:
            st.info("No brands to suggest with these choices. Try clearing the industry filter.")
        else:
            st.markdown(f"#### Brands to research, scored out of {SPONSOR_MAX}")
            m = st.columns(4)
            m[0].metric("Brands scored", len(pros))
            m[1].metric("In open categories", int(pros["open_category"].sum()))
            m[2].metric("Already work with your side", int((pros["yours_pts"] > 0).sum()),
                        help="For a team: brands sponsoring one of your athletes. For an athlete: brands sponsoring your team.")
            m[3].metric("Top score", f"{int(pros['score'].max())} / {SPONSOR_MAX}")

            with st.expander("How the score works (every indicator)"):
                st.markdown(_html_table([("Indicator", False), ("What it means", False), ("Points", True)],
                                        [[n, d, f"up to {mx}" if mx > 1 and k_ == "reach_pts" else str(mx)] for k_, n, mx, d in SPONSOR_INDICATORS]),
                            unsafe_allow_html=True)
                st.caption("The points are a simple, fixed rule so anyone can check them. They rank who to research first. "
                           "They do not predict who will say yes, and they do not use exclusivity terms or budgets, which are not public.")

            # stacked bar: where each top brand's points come from
            top = pros.head(12)
            parts = top.melt(id_vars=["brand", "score"], value_vars=[k_ for k_, *_ in SPONSOR_INDICATORS], var_name="k", value_name="points")
            parts["indicator"] = parts["k"].map({k_: n for k_, n, *_ in SPONSOR_INDICATORS})
            parts = parts[parts["points"] > 0]
            st.altair_chart(alt.Chart(parts).mark_bar().encode(
                y=alt.Y("brand:N", sort=top["brand"].tolist(), title=None, axis=alt.Axis(labelLimit=220)),
                x=alt.X("sum(points):Q", title="Score", scale=alt.Scale(domain=[0, SPONSOR_MAX]), axis=alt.Axis(tickMinStep=1, format="d")),
                color=alt.Color("indicator:N", title=None, sort=[n for _, n, *_ in SPONSOR_INDICATORS],
                                scale=alt.Scale(domain=[n for _, n, *_ in SPONSOR_INDICATORS],
                                                range=["#e2b354", "#b9d1f0", "#ede5e0", "#7fe3a8", "#c792ea", "#f0a35e", "#b9d1f0"]),
                                legend=alt.Legend(orient="bottom", columns=4)),
                order=alt.Order("k:N"),
                tooltip=["brand", "indicator", "points", "score"]).properties(height=28 * len(top) + 70), width="stretch")
            st.caption("Each colour is one indicator, so you can see why a brand ranks where it does.")

            show_n = st.radio("Show", [12, 30, len(pros)], horizontal=True, key="fs_n",
                              format_func=lambda n: "Top 12" if n == 12 else "Top 30" if n == 30 else f"All {len(pros)}")
            rows = list(pros.head(show_n).iterrows())
            for i in range(0, len(rows), 2):
                for col, (_, r) in zip(st.columns(2), rows[i:i + 2]):
                    tags = []
                    if r["open_category"]:
                        tags.append('<span class="rise-pill" style="background:#e2b354;color:#2b3750">Open category</span>')
                    else:
                        tags.append('<span class="rise-pill">Category covered: check exclusivity</span>')
                    if r["your_people"]:
                        tags.append(f'<span class="rise-pill">Works with {r["your_people"]}</span>')
                    if r["backs_league"]:
                        tags.append('<span class="rise-pill">League partner</span>')
                    if r["priced_deals"]:
                        tags.append(f'<span class="rise-pill">Published spend {_short_usd(r["disclosed_usd"])}</span>')
                    if r["recent_pts"]:
                        tags.append(f'<span class="rise-pill">Recent deal {r["latest_start"][:7]}</span>')
                    if r["news_mentions"]:
                        tags.append(f'<span class="rise-pill">In the news ×{r["news_mentions"]}</span>')
                    srcs = " · ".join(f'<a href="{u}" target="_blank">source {n + 1}</a>' for n, u in enumerate(r["sources"]))
                    with col.container(border=True):
                        st.markdown(
                            f'<div style="display:flex;justify-content:space-between;gap:.6rem;align-items:baseline">'
                            f'<div style="font-weight:700;font-size:1.1rem;color:#ede5e0;display:flex;gap:.6rem;align-items:center">{brand_logo(r["brand"], 32)}{r["brand"]}</div>'
                            f'<div style="font-weight:800;font-size:1.25rem;color:#e2b354;white-space:nowrap">{int(r["score"])}'
                            f'<span style="font-size:.75rem;color:#b9d1f0;font-weight:600"> / {SPONSOR_MAX}</span></div></div>'
                            f'<div style="color:#b9d1f0;font-size:.8rem;margin:.15rem 0 .45rem">{cap(r["industry"])} · {r["activity"]} deal(s) with '
                            f'{r["reach"]} partner(s) · {r["deal_types"]}</div>'
                            f'<div style="line-height:1.95">{" ".join(tags)}</div>'
                            f'<div style="color:#dfe3ea;font-size:.82rem;margin-top:.4rem">Works with: {r["works_with"]}</div>'
                            f'<div style="font-size:.8rem;margin-top:.3rem">{srcs}</div>'.replace("$", "&#36;"), unsafe_allow_html=True)

            tbl = pros.drop(columns=["sources"]).rename(columns={
                "score": "Score", "brand": "Brand", "industry": "Industry", "open_category": "Open category", "reach": "Partners",
                "activity": "Deals", "works_with": "Works with", "your_people": "Works with your side", "backs_league": "League deal",
                "backs_teams": "Team deals", "backs_athletes": "Athlete deals", "disclosed_usd": "Published spend",
                "priced_deals": "Deals with a price", "latest_start": "Latest deal start", "news_mentions": "Headlines (180 days)",
                "deal_types": "Deal types", "confirmed_share": "Share Confirmed",
                **{k_: f"Points: {n}" for k_, n, *_ in SPONSOR_INDICATORS}})
            tbl["Industry"] = tbl["Industry"].map(cap)
            tbl["Published spend"] = tbl["Published spend"].map(lambda v: "" if pd.isna(v) else f"${v:,.0f}")
            tbl["Share Confirmed"] = tbl["Share Confirmed"].map(lambda v: f"{v:.0%}")
            export_button(tbl, "sponsor_prospects", "Download every brand and indicator (CSV)")

        with st.expander(f"Current partners on record for {fs_name} ({len(cur)})"):
            if cur.empty:
                st.caption("No deals on record yet.")
            else:
                st.markdown(_html_table([("Brand", False), ("Industry", False), ("Type", False), ("Label", False)],
                                        [[f'<a href="{d["source_url"]}" target="_blank">{d["brand"]}</a>',
                                          f'<span class="rise-pill">{d["industry"]}</span>', d["deal_type"],
                                          label_tier(d)] for _, d in cur.iterrows()]), unsafe_allow_html=True)

        if fs_kind == "A team":
            _mkt = teams_df[teams_df["id"] == fs_id]["city"].iloc[0]
            lp = view["local_partners"]
            local = lp[(lp["city"] == _mkt) & (lp["type"] == "women-owned business")] if not lp.empty else lp
            with st.expander(f"Local women-owned businesses in {_mkt} ({len(local)})"):
                st.caption("Smaller, local prospects from the Planner data. Website links are public pages only.")
                if local.empty:
                    st.caption("None on record for this city.")
                else:
                    st.markdown(_html_table([("Business", False), ("What it does", False), ("Website", False)],
                                            [[f'<a href="{r["source_url"]}" target="_blank">{r["name"]}</a>', cap(r["focus_area"]) or "",
                                              f'<a href="{r["contact_url"]}" target="_blank">website</a>' if isinstance(r["contact_url"], str) and r["contact_url"] else ""]
                                             for _, r in local.iterrows()]), unsafe_allow_html=True)

        if not pros.empty:
            _md = [f"# Sponsor prospects for {fs_name}", "", "For information only. Not financial, investment, or legal advice.",
                   "Built from deals on record in RISE. Exclusivity and budgets are not known.",
                   f"Score is out of {SPONSOR_MAX}: " + "; ".join(f"{n} ({mx})" for _, n, mx, _ in SPONSOR_INDICATORS) + ".", ""]
            for _, r in pros.iterrows():
                _md.append(f"- **{r['brand']}** ({r['industry']}), score {int(r['score'])}/{SPONSOR_MAX}: {sponsor_reason(r)}. "
                           f"Sources: {', '.join(r['sources'])}")
            st.download_button("Download this list", "\n".join(_md), file_name=f"sponsor_prospects_{fs_name.replace(' ', '_')}.md")

# ---------------------------------------------------------------- who to follow
_NO_FOCUS = "covers women's sports"


if PAGE == "Who to follow":
    st.caption("Public accounts only. Follower counts appear only where a published source states them; blanks are left blank. "
               "RISE does not collect personal phone numbers or email addresses.")
    inf = view["influencers"]
    try:
        acc = pd.read_csv(DATA_DIR / "x_accounts.csv", dtype=str, keep_default_na=False)
    except Exception:  # noqa: BLE001
        acc = pd.DataFrame(columns=["handle", "name", "category", "note"])
    if "category" not in acc:
        acc["category"] = "Other"
    ath = add_team_name(view["athletes"], teams_df)
    explain("Voices a brand could <b>partner with</b> or learn from: creators, podcasts, shows and media brands that already have the women's sports "
            "audience, plus the athletes in RISE. Each card says why they matter. The league and team accounts everyone already follows are left out.")
    t_inf, t_ath = st.tabs([f"Creators, shows and media ({len(inf)})", f"Athletes ({len(ath)})"])
    t_acc = t_web = None

    with t_inf:
        if inf.empty:
            st.info("No influencers on record yet. Add rows under Data, Add or edit data (table: influencers).")
        else:
            m = st.columns(4)
            m[0].metric("Voices on record", len(inf))
            m[1].metric("Creators", int((inf["kind"] == "creator").sum()))
            m[2].metric("Podcasts, shows and media", int(inf["kind"].isin(["podcast or show", "media brand", "media personality"]).sum()))
            m[3].metric("With a published follower count", int(inf["followers"].notna().sum()))
            f1, f2, f3 = st.columns([2, 1.4, 1.6])
            kinds = [k for k in ("creator", "podcast or show", "media personality", "media brand", "athlete") if k in set(inf["kind"])]
            k_pick = f1.multiselect("Type", kinds, format_func=cap, key="inf_kind", placeholder="All types")
            p_pick = f2.multiselect("Platform", sorted(inf["platform"].dropna().unique()), key="inf_plat", placeholder="All platforms")
            q = f3.text_input("Search name or topic", key="inf_q", placeholder="e.g. fashion, soccer, podcast")
            sub = inf
            if k_pick:
                sub = sub[sub["kind"].isin(k_pick)]
            if p_pick:
                sub = sub[sub["platform"].isin(p_pick)]
            if q.strip():
                ql = q.strip().lower()
                sub = sub[sub["name"].str.lower().str.contains(ql, regex=False) | sub["focus"].fillna("").str.lower().str.contains(ql, regex=False)]
            withf = sub.dropna(subset=["followers"]).sort_values("followers", ascending=False)
            if len(withf) >= 3:
                st.markdown("#### Largest published followings")
                st.altair_chart(_hbar(withf.head(12), "followers", "name", "Name"), width="stretch")
                st.caption("Each number is as stated by its source, on the platform named on the card. Platforms are not directly comparable.")
            st.markdown(f"#### {len(sub)} to consider")
            sub = sub.sort_values(["followers", "name"], ascending=[False, True], na_position="last")
            show_all = len(sub) <= 18 or st.toggle(f"Show all {len(sub)}", key="inf_all")
            rows = list((sub if show_all else sub.head(18)).iterrows())
            for i in range(0, len(rows), 3):
                for col, (_, r) in zip(st.columns(3), rows[i:i + 3]):
                    fol = f'{r["followers"]:,.0f}' if pd.notna(r["followers"]) else "not published"
                    link = (f'<a href="{r["profile_url"]}" target="_blank">@{r["handle"]}</a>' if isinstance(r["profile_url"], str) and r["profile_url"]
                            and isinstance(r["handle"], str) and r["handle"] else "")
                    where = f' · {r["city"]}' if isinstance(r["city"], str) and r["city"] else ""
                    with col.container(border=True):
                        st.markdown(
                            f'<div style="display:flex;gap:.7rem;align-items:center">{avatar(r["name"], None, 42)}'
                            f'<div><div style="font-weight:700;color:#ede5e0">{r["name"]}</div>'
                            f'<div style="font-size:.8rem">{link}</div></div></div>'
                            f'<div style="margin:.5rem 0 .3rem;line-height:1.9"><span class="rise-pill">{r["kind"]}</span> '
                            f'<span class="rise-pill">{r["platform"]}</span></div>'
                            f'<div style="color:#dfe3ea;font-size:.86rem"><b style="color:#edca85">Why:</b> {("covers " + r["focus"]) if isinstance(r["focus"], str) else _NO_FOCUS}{where}</div>'
                            f'<div style="display:flex;justify-content:space-between;align-items:baseline;margin-top:.5rem">'
                            f'<span style="color:#b9d1f0;font-size:.72rem;letter-spacing:.08em;text-transform:uppercase;font-weight:600">Followers</span>'
                            f'<b style="color:#e2b354">{fol}</b></div>'
                            f'<div style="font-size:.76rem;color:#b9d1f0;margin-top:.3rem">{label_tier(r)} · '
                            f'<a href="{r["source_url"]}" target="_blank">source</a></div>', unsafe_allow_html=True)
            _as_table(sub, "influencers")

    with t_ath:
        if ath.empty:
            st.info("No athletes match the current filters.")
        else:
            n_deals = view["athlete_deals"].groupby("athlete_id").size() if not view["athlete_deals"].empty else pd.Series(dtype=int)
            a2 = ath.assign(deals=ath["id"].map(n_deals).fillna(0).astype(int)).sort_values("social_followers", ascending=False, na_position="last")
            st.caption("The athletes already in RISE, ranked by public follower count. Open a profile for deals and city ties.")
            st.altair_chart(_hbar(a2.dropna(subset=["social_followers"]).head(15), "social_followers", "name", "Athlete"), width="stretch")
            with st.container(key="panel_wtf_ath"):
                st.markdown(_html_table([("Athlete", False), ("Team", False), ("Brand deals", True), ("Followers", True)],
                                        [[f'{avatar(a["name"], a["team_id"], 26)}&nbsp; {a["name"]}', a["team"] if isinstance(a["team"], str) else "",
                                          int(a["deals"]), "" if pd.isna(a["social_followers"]) else f'{a["social_followers"]:,.0f}']
                                         for _, a in a2.iterrows()]), unsafe_allow_html=True)


# ---------------------------------------------------------------- campaign results
def _result_value(r) -> str:
    """A published result as short text: 1.2B, $4.5M, 37%."""
    if pd.isna(r["value"]):
        return ""
    if r["unit"] == "USD":
        return _short_usd(r["value"])
    if r["unit"] == "percent":
        return f'{r["value"]:g}%'
    return _short_usd(r["value"]).replace("$", "")


if PAGE == "Campaign results":
    st.caption("Results are shown exactly as each source published them. Most are reported by the brand or its agency, measured in "
               "different ways over different periods, so treat comparisons as a guide. No source publishes a true success rate, "
               "and RISE does not invent one. Not financial advice.")
    cr = view["campaign_results"]
    if cr.empty:
        st.info("No campaign results on record yet. Add rows under Data, Add or edit data (table: campaign_results).")
    else:
        f1, f2, f3, f4 = st.columns(4)
        lg = f1.multiselect("League", sorted(cr["league"].dropna().unique()), key="cr_lg", placeholder="All leagues")
        pt = f2.multiselect("Run with", [x for x in ("league", "team", "athlete", "event", "other") if x in set(cr["partner_type"].dropna())],
                            format_func=lambda x: {"league": "A league", "team": "A team", "athlete": "An athlete", "event": "An event", "other": "Other"}[x],
                            key="cr_pt", placeholder="Anyone")
        br = f3.multiselect("Brand", sorted(cr["brand"].dropna().unique()), key="cr_br", placeholder="All brands")
        q = f4.text_input("Search", key="cr_q", placeholder="e.g. TikTok, jersey, pledge")
        sub = cr
        if lg:
            sub = sub[sub["league"].isin(lg)]
        if pt:
            sub = sub[sub["partner_type"].isin(pt)]
        if br:
            sub = sub[sub["brand"].isin(br)]
        if q.strip():
            ql = q.strip().lower()
            hay = (sub["campaign"].fillna("") + " " + sub["what_they_did"].fillna("") + " " + sub["platforms"].fillna("") + " " + sub["partner"].fillna("")).str.lower()
            sub = sub[hay.str.contains(ql, regex=False)]
        if sub.empty:
            st.info("Nothing matches. Clear a filter.")
        else:
            num = sub.dropna(subset=["value"])
            m = st.columns(4)
            m[0].metric("Campaigns", sub["campaign"].nunique())
            m[1].metric("Brands and organisations", sub["brand"].nunique())
            m[2].metric("Published results", len(sub))
            m[3].metric("With a number", len(num), help="Results where the source gives a figure. The rest are described in words.")

            c1, c2 = st.columns(2, gap="large")
            with c1:
                st.markdown("#### What gets measured")
                st.altair_chart(_hbar(sub.groupby("metric").size().reset_index(name="results"), "results", "metric", "Measure"), width="stretch")
            with c2:
                st.markdown("#### Campaigns by league")
                by_lg = sub.assign(league=sub["league"].fillna("Multi or none")).groupby("league")["campaign"].nunique().reset_index(name="campaigns")
                st.altair_chart(_hbar(by_lg, "campaigns", "league", "League", LIME), width="stretch")

            if not num.empty:
                st.markdown("#### Compare published results")
                opts = num.groupby(["metric", "unit"]).size().sort_values(ascending=False)
                labels = {(mt, un): f"{cap(mt)} ({'US dollars' if un == 'USD' else 'percent' if un == 'percent' else 'count'}), {n} result(s)"
                          for (mt, un), n in opts.items()}
                pick = st.selectbox("Measure", list(labels), format_func=lambda k_: labels[k_], key="cr_metric")
                one = (num[(num["metric"] == pick[0]) & (num["unit"] == pick[1])].sort_values("value", ascending=False)
                       .drop_duplicates(subset=["brand", "campaign"]).head(15))     # one bar per campaign: its largest figure
                one = one.assign(what=one["brand"] + ": " + one["campaign"], shown=one.apply(_result_value, axis=1))
                base = alt.Chart(one).encode(y=alt.Y("what:N", sort="-x", title=None, axis=alt.Axis(labelLimit=380)),
                                             tooltip=["campaign", "brand", "partner", "league", "result_text", "label"])
                xs = alt.X("value:Q", title=None, axis=alt.Axis(format="~s" if pick[1] != "percent" else "d"))
                st.altair_chart((base.mark_bar(color=VIOLET, cornerRadiusEnd=3).encode(x=xs)
                                 + base.mark_text(align="left", dx=5, color="#ede5e0", fontSize=11).encode(x=xs, text="shown:N")
                                 ).properties(height=max(120, 30 * len(one))), width="stretch")
                st.caption("Same measure, but each source counts it its own way and over its own period. Hover over a bar for the source's wording.")

            st.markdown("#### Side by side")
            names = sub.groupby("campaign")["value"].count().sort_values(ascending=False).index.tolist()
            chosen = st.multiselect("Pick campaigns to compare", names, default=names[:3], key="cr_cmp", max_selections=5)
            if chosen:
                rows_ = []
                for cname in chosen:
                    g = sub[sub["campaign"] == cname]
                    h = g.iloc[0]
                    res = "<br>".join(f'<b style="color:#e2b354">{cap(r["metric"])}</b>: '
                                      + (r["result_text"] if isinstance(r["result_text"], str) and r["result_text"] else _result_value(r))
                                      for _, r in g.iterrows())
                    rows_.append([cname, h["brand"], h["partner"] if isinstance(h["partner"], str) else "",
                                  h["league"] if isinstance(h["league"], str) else "", h["platforms"] if isinstance(h["platforms"], str) else "", res])
                with st.container(key="panel_cr_cmp"):
                    st.markdown(_html_table([("Campaign", False), ("Brand", False), ("With", False), ("League", False), ("Where it ran", False),
                                             ("Published results", False)], rows_), unsafe_allow_html=True)

            st.markdown(f"#### All {sub['campaign'].nunique()} campaigns")
            groups = list(sub.groupby("campaign", sort=False))
            groups.sort(key=lambda kv: str(kv[1]["start_date"].max() or ""), reverse=True)
            show_all = len(groups) <= 12 or st.toggle(f"Show all {len(groups)}", key="cr_all")
            groups = groups if show_all else groups[:12]
            for i in range(0, len(groups), 2):
                for col, (cname, g) in zip(st.columns(2), groups[i:i + 2]):
                    h = g.iloc[0]
                    who = h["brand"] + (f' × {h["partner"]}' if isinstance(h["partner"], str) and h["partner"] else "")
                    pills = " ".join(f'<span class="rise-pill">{x}</span>' for x in (h["league"], h["sport"]) if isinstance(x, str) and x)
                    when = h["start_date"][:7] if isinstance(h["start_date"], str) and h["start_date"] else ""
                    lines = ""
                    for _, r in g.iterrows():
                        txt = r["result_text"] if isinstance(r["result_text"], str) and r["result_text"] else _result_value(r)
                        lines += (f'<div class="rise-row"><b style="color:#e2b354">{cap(r["metric"])}</b>: {txt} '
                                  f'<span class="meta">{label_tier(r)} · <a href="{r["source_url"]}" target="_blank">source</a></span></div>')
                    with col.container(border=True):
                        st.markdown(
                            f'<div style="font-weight:700;font-size:1.05rem;color:#ede5e0">{cname}</div>'
                            f'<div style="color:#b9d1f0;font-size:.82rem;margin:.15rem 0 .4rem">{who}{" · " + when if when else ""}'
                            f'{" · " + h["platforms"] if isinstance(h["platforms"], str) and h["platforms"] else ""}</div>'
                            f'<div style="margin-bottom:.4rem">{pills}</div>'
                            f'<div style="color:#dfe3ea;font-size:.88rem;margin-bottom:.3rem">{h["what_they_did"] if isinstance(h["what_they_did"], str) else ""}</div>'
                            f'{lines}'.replace("$", "&#36;"), unsafe_allow_html=True)
            _as_table(sub, "campaign_results", "Show every result as a table")


def arena_panel(r, team: str) -> None:
    """Everything on record about one arena: the building, who else uses it, and the crowds."""
    partner = r["naming_rights_partner"] if isinstance(r["naming_rights_partner"], str) and r["naming_rights_partner"].strip() else None
    owner = r["owner_entity"] if isinstance(r["owner_entity"], str) and r["owner_entity"].strip() else None
    facts = data["arena_facts"][data["arena_facts"]["team_id"] == r["team_id"]] if "arena_facts" in data and not data["arena_facts"].empty else pd.DataFrame()

    def one(kind):
        f = facts[facts["fact"] == kind] if not facts.empty else facts
        return f

    cap_, opened, att = one("capacity"), one("year opened"), one("average attendance")
    att = att.sort_values("season") if not att.empty else att
    latest_att = att.iloc[-1] if not att.empty else None
    metric_row([
        ("Seats for basketball", None if cap_.empty or pd.isna(cap_["value"].max()) else f'{cap_["value"].max():,.0f}'),
        ("Opened", None if opened.empty or pd.isna(opened["value"].iloc[0]) else str(int(opened["value"].iloc[0]))),
        (f"Average crowd, {int(float(latest_att['season']))}" if latest_att is not None and not _is_blank(latest_att["season"]) else "Average crowd",
         None if latest_att is None or pd.isna(latest_att["value"]) else f'{latest_att["value"]:,.0f}',
         "Average home attendance for this team's games, as published."),
        ("Naming partner", partner),
    ])
    lines = [f"<b>{team}</b> play at <b>{r['arena_name']}</b>."]
    if partner:
        lines.append(f"The name is sponsored by {partner}.")
    if owner:
        lines.append(f"The building is owned by {owner}.")
    if latest_att is not None and not cap_.empty and pd.notna(latest_att["value"]) and pd.notna(cap_["value"].max()) and cap_["value"].max():
        lines.append(f"The average crowd fills about {latest_att['value'] / cap_['value'].max():.0%} of the basketball seats.")
    explain(" ".join(lines))
    if facts.empty:
        st.caption("More detail on this building (other tenants, other events, crowds) has not been added yet.")
    else:
        if len(att) > 1:
            st.markdown("#### Average home crowd by season")
            st.altair_chart(_hbar(att.assign(season=att["season"].astype(float).astype(int).astype(str)), "value", "season", "Season"), width="stretch")
        groups = [("Who else plays here", "other tenant"), ("What else happens here", "other events"), ("Who runs it", "operator"),
                  ("Size", "capacity"), ("Sell-outs", "sellouts"), ("Changes coming", "venue change")]
        cards = ""
        for title, kind in groups:
            f = one(kind)
            if f.empty:
                continue
            body = ""
            for _, x in f.iterrows():
                val = "" if pd.isna(x["value"]) else f'<b style="color:#e2b354">{x["value"]:,.0f}</b> '
                season = "" if _is_blank(x["season"]) else f' ({int(float(x["season"]))})'
                body += (f'<div class="w">{val}{x["text"] if isinstance(x["text"], str) else ""}{season} '
                         f'<a href="{x["source_url"]}" target="_blank" style="font-size:.76rem">source</a></div>')
            cards += f'<div class="rise-item"><div class="t">{title}</div>{body}</div>'
        if cards:
            st.markdown(f'<div class="rise-items">{cards}</div>'.replace("$", "&#36;"), unsafe_allow_html=True)
    st.markdown(f'<div style="font-size:.78rem;color:#b9d1f0">{label_tier(r)} · '
                f'<a href="{r["source_url"]}" target="_blank">source for the arena</a></div>', unsafe_allow_html=True)


# ---------------------------------------------------------------- arenas (click a card for the full picture)
def _pick_arena(tid) -> None:
    st.session_state["arena_pick"] = tid


if PAGE == "Arenas":
    ar = add_team_name(view["arenas"], teams_df)
    af = data["arena_facts"]
    if ar.empty:
        st.info("No arenas match the current filters.")
    else:
        pick = st.session_state.get("arena_pick")
        if pick in set(ar["team_id"]):
            r = ar[ar["team_id"] == pick].iloc[0]
            st.button("← All arenas", on_click=_pick_arena, args=(None,), key="arena_back")
            st.markdown(f'<div class="rise-head" style="display:flex;gap:1.1rem;align-items:center">{badge(r["team_id"], r["team"], 64)}'
                        f'<div><div class="name">{r["arena_name"]}</div><span class="rise-chip">Home of the {r["team"]}</span></div></div>',
                        unsafe_allow_html=True)
            arena_panel(r, r["team"])
        else:
            caps = af[af["fact"] == "capacity"].groupby("team_id")["value"].max() if not af.empty else pd.Series(dtype=float)
            att = af[af["fact"] == "average attendance"] if not af.empty else af
            att_latest = att.sort_values("season").groupby("team_id").tail(1).set_index("team_id") if not att.empty else pd.DataFrame()
            shared = af[(af["fact"] == "other tenant") & ~af["text"].fillna("").str.startswith("No other")].groupby("team_id").size() if not af.empty else pd.Series(dtype=int)
            named = int(ar["naming_rights_partner"].fillna("").astype(str).str.strip().ne("").sum())
            metric_row([("Arenas", len(ar)), ("With a naming partner", named),
                        ("Shared with another team", int((ar["team_id"].map(shared).fillna(0) > 0).sum()) or None),
                        ("Biggest average crowd", None if att_latest.empty else f'{att_latest["value"].max():,.0f}',
                         "Highest average home attendance among these teams, latest season on record.")])
            explain("Where each team plays. <b>Click an arena</b> to see how big it is, who else plays there, what other events it hosts, "
                    "and how many fans the team draws.")
            if not att_latest.empty:
                st.markdown("#### Average home crowd, latest season")
                crowd = att_latest.reset_index().assign(team=lambda d: d["team_id"].map(teams_df.set_index("id")["name"]))
                st.altair_chart(_hbar(crowd, "value", "team", "Team"), width="stretch")
                st.caption("Average attendance across each team's home games, as published. A few teams played some games in larger buildings.")
            st.markdown("#### All arenas")
            rows = list(ar.sort_values("team").iterrows())
            for i in range(0, len(rows), 3):
                for col, (_, r) in zip(st.columns(3), rows[i:i + 3]):
                    tid = r["team_id"]
                    partner = r["naming_rights_partner"] if isinstance(r["naming_rights_partner"], str) and r["naming_rights_partner"].strip() else None
                    bits = []
                    if tid in caps.index and pd.notna(caps[tid]):
                        bits.append(f'<span class="k">Seats</span> <b>{caps[tid]:,.0f}</b>')
                    if not att_latest.empty and tid in att_latest.index:
                        bits.append(f'<span class="k">Avg crowd</span> <b>{att_latest.loc[tid, "value"]:,.0f}</b>')
                    if shared.get(tid, 0):
                        bits.append(f'<span class="k">Shared with</span> <b>{_count(shared[tid], "other team")}</b>')
                    with col.container(border=True):
                        st.markdown(
                            f'<div style="display:flex;gap:.7rem;align-items:center">{badge(tid, r["team"], 40)}'
                            f'<div style="color:#b9d1f0;font-size:.85rem;font-weight:600">{r["team"]}</div></div>'
                            f'<div style="font-family:Playfair Display,serif;font-weight:600;font-size:1.25rem;color:#ede5e0;margin-top:.55rem">{r["arena_name"]}</div>'
                            + (f'<div style="margin-top:.35rem"><span class="rise-pill">Naming partner: {partner}</span></div>' if partner else "")
                            + (f'<div class="rise-item" style="background:none;border:none;padding:.5rem 0 0"><div class="f">{" &nbsp;·&nbsp; ".join(bits)}</div></div>' if bits else ""),
                            unsafe_allow_html=True)
                        st.button("Open arena", key=f"arena_{tid}", on_click=_pick_arena, args=(tid,), width="stretch")
            export_button(ar, "arenas")


# ---------------------------------------------------------------- fan interest
def _bar_rows(df: pd.DataFrame, value_col: str, label, value_fmt, extra=None) -> str:
    """Ranked horizontal bars as HTML, so each row can carry a team badge."""
    top = df[value_col].max() or 1
    out = ""
    for _, r in df.iterrows():
        out += (f'<div class="rise-rank"><div class="l">{label(r)}</div>'
                f'<div class="track"><div class="fill" style="width:{max(r[value_col] / top * 100, 1):.1f}%"></div></div>'
                f'<div class="v">{value_fmt(r)}</div><div class="x">{extra(r) if extra else ""}</div></div>')
    return out.replace("$", "&#36;")


if PAGE == "Whitespace":
    _deals = data["deals"]
    ws_grid = ws_team_grid(_deals, data["teams"])
    ws_league = ws_league_partners(_deals)
    ws_sum = ws_category_summary(ws_grid, ws_league, data["athlete_deals"])
    _cov_path = DATA_DIR / "sponsor_coverage.csv"
    ws_cov = ws_coverage(_deals, data["teams"], pd.read_csv(_cov_path) if _cov_path.exists() else None)
    _held = _deals[_deals["id"].isin(WEB_HOLD["deals"])] if WEB_LIMITED else _deals.iloc[0:0]      # counted, but not named, on the public page
    _held_names = set(_held["partner"])
    explain("Which sponsor categories each team has a partner in, built only from deals RISE can source. Use it to spot categories "
            "where few teams have a partner. Everything marked <b>none on record</b> is an <b>ESTIMATE</b>.")
    st.markdown(f'<div class="rise-est-banner"><span class="tag">ESTIMATE</span><span class="t">{WS_CAVEAT}</span></div>',
                unsafe_allow_html=True)
    n_teams = int(ws_sum["teams_total"].iloc[0])
    st.markdown("#### Across the league")
    st.caption(f"How many of the {n_teams} teams have a partner on record in each category. Shortest bars first.")
    rows_html = ""
    for _, r in ws_sum.iterrows():
        _lp = [re.sub(r"\s*\(.*?\)", "", x) for x in r["league_partners"]]
        lg = (f'<span class="rise-pill" title="{_html.escape(", ".join(r["league_partners"]))}">League: {_lp[0][:22]}'
              + (f' +{len(_lp) - 1}' if len(_lp) > 1 else "") + '</span>') if _lp else ""
        rows_html += (f'<div class="rise-rank"><div class="l">{cap(r["category"])}</div>'
                      f'<div class="track"><div class="fill" style="width:{max(100 * r["teams_with"] / n_teams, 1):.1f}%"></div></div>'
                      f'<div class="v">{r["teams_with"]} of {n_teams}</div><div class="x">{lg}</div></div>')
    st.markdown(f'<div class="rise-panel wide">{rows_html}</div>', unsafe_allow_html=True)
    st.caption("A league partner matters: league-wide deals can limit what a team may sell in the same category.")

    st.markdown("#### Team by team")
    st.caption("Gold = a partner on record (hover for the name). Dark = none on record. The number is how many partners RISE has for that team.")
    cats = list(ws_sum.sort_values("teams_with", ascending=False)["category"])
    head = "".join(f'<div class="h"><span>{cap(c)}</span></div>' for c in cats)
    body = ""
    for _, t in ws_cov.sort_values("deals_on_record", ascending=False).iterrows():
        cells = ""
        for c in cats:
            ps = ws_grid[(ws_grid["team_id"] == t["team_id"]) & (ws_grid["category"] == c)]["partners"].iloc[0]
            _named = [x for x in ps if x not in _held_names]
            cells += (f'<div class="c on" title="{_html.escape(", ".join(_named) or "Partner on record")}">{len(ps) if len(ps) > 1 else ""}</div>' if ps
                      else '<div class="c" title="None on record"></div>')
        body += (f'<div class="t">{badge(t["team_id"], t["team"], 22)} {t["team"]}</div>{cells}'
                 f'<div class="n">{t["deals_on_record"]} · {t["rating"]}</div>')
    st.markdown(f'<div class="rise-wsgrid" style="grid-template-columns: 13rem repeat({len(cats)}, 1fr) 7rem">'
                f'<div></div>{head}<div class="h"><span>On record · coverage</span></div>{body}</div>', unsafe_allow_html=True)

    st.markdown("#### One team in detail")
    w1, w2 = st.columns([1.3, 3])
    _ws_teams = list(ws_cov.sort_values("team")["team"])
    pick = w1.selectbox("Team", _ws_teams, key="ws_team",
                        index=_ws_teams.index("Chicago Sky") if IS_WEB and "Chicago Sky" in _ws_teams else 0)
    crow = ws_cov[ws_cov["team"] == pick].iloc[0]
    w2.markdown(f'<div class="rise-explain"><b>Coverage: {crow["rating"]}.</b> RISE has {crow["deals_on_record"]} partner(s) on record for '
                f'this team. ' + ("Partners still being verified are counted but not named on this page." if WEB_LIMITED else crow["why"])
                + '</div>', unsafe_allow_html=True)
    tv = ws_team_view(crow["team_id"], ws_grid, ws_sum)
    tdeals = _deals[(_deals["team_id"] == crow["team_id"]) & ~_deals["id"].isin(_held["id"])]
    none_cards, have_cards = "", ""
    for _, r in tv.iterrows():
        if r["n"]:
            links = " · ".join(f'<a href="{d["source_url"]}" target="_blank">{d["partner"]}</a> <span class="k">{d["deal_type"]}</span>'
                               for _, d in tdeals[tdeals["industry"] == r["category"]].drop_duplicates("partner").iterrows())
            if not links:
                links = "A partner is on record; the name is held back until it is verified."
            have_cards += (f'<div class="rise-item lab-Confirmed"><div class="t">{cap(r["category"])}</div><div class="w">{links}</div>'
                           f'<div class="m">{r["others_with"]} other team(s) also have a partner here</div></div>')
        else:
            bits = [f'{r["others_with"]} other team(s) have a partner here' if r["others_with"] else "No team has a partner on record here"]
            if r["league_partners"]:
                bits.append("League partner: " + ", ".join(r["league_partners"][:3]))
            ath = (f'<div class="w"><span class="k">Brands already working with WNBA athletes</span> {", ".join(r["athlete_only_brands"][:6])}</div>'
                   if r["athlete_only_brands"] else "")
            none_cards += (f'<div class="rise-item lab-Rumor"><div class="t">{cap(r["category"])}</div>'
                           f'<div class="w">{". ".join(bits)}.</div>{ath}<div class="m">⚠️ ESTIMATE · none on record</div></div>')
    if none_cards:
        st.markdown(f"**None on record ({int((tv['n'] == 0).sum())})**")
        st.markdown(f'<div class="rise-items">{none_cards}</div>', unsafe_allow_html=True)
    if have_cards:
        st.markdown(f"**Partner on record ({int((tv['n'] > 0).sum())})**")
        st.markdown(f'<div class="rise-items">{have_cards}</div>', unsafe_allow_html=True)
    if not WEB_LIMITED:
        export_button(ws_grid.assign(partners=ws_grid["partners"].map("; ".join)), "category_whitespace")


if PAGE == "Transactions":
    tx = view.get("transactions", pd.DataFrame())
    if WEB_LIMITED and not tx.empty:
        tx = tx[~tx["id"].isin(WEB_HOLD["transactions"])]
    explain("Every WNBA ownership deal RISE can source: who bought, from whom, how much of the team, at what price, and whether it "
            "gave control. <b>Confirmed</b> means a party to the deal announced it. <b>Reported</b> means a named outlet reported a "
            "done or agreed deal. <b>Rumor</b> means outlets report talks, with nothing agreed. A blank means the detail was not published.")
    if tx.empty:
        st.info("No ownership deals on record yet.")
    else:
        tx = tx.copy()
        tx["team"] = tx["team_id"].map(dict(zip(data["teams"]["id"], data["teams"]["name"]))).fillna("New expansion team")
        f1, f2, f3, f4 = st.columns(4)
        t_sel = f1.multiselect("Team", sorted(tx["team"].unique()), key="tx_team")
        k_sel = f2.multiselect("Kind of deal", sorted(tx["deal_type"].unique()), key="tx_kind")
        l_sel = f3.multiselect("Label", [l for l in LABELS if l in set(tx["label"])], key="tx_label")
        priced = f4.checkbox("Only deals with a published price or valuation", key="tx_priced")
        shown = tx
        if t_sel:
            shown = shown[shown["team"].isin(t_sel)]
        if k_sel:
            shown = shown[shown["deal_type"].isin(k_sel)]
        if l_sel:
            shown = shown[shown["label"].isin(l_sel)]
        if priced:
            shown = shown[shown["price_usd"].notna() | shown["implied_valuation_usd"].notna()]
        metric_row([("Deals on record", f"{len(shown)}"),
                    ("With a published price or valuation", f"{int((shown['price_usd'].notna() | shown['implied_valuation_usd'].notna()).sum())}"),
                    ("Reported", f"{int((shown['label'] == 'Reported').sum())}"),
                    ("Confirmed", f"{int((shown['label'] == 'Confirmed').sum())}"),
                    ("Rumor", f"{int((shown['label'] == 'Rumor').sum())}")])
        if shown.empty:
            st.info("No deals match these filters.")
        else:
            _combined = shown["scope"].eq("combined with NBA team")
            _fig = shown["implied_valuation_usd"].fillna(shown["price_usd"])
            chart_df = shown.assign(when=pd.to_datetime(shown["date"]),
                                    size=_fig.where(~_combined).fillna(0),       # a combined NBA+WNBA figure is not a WNBA team figure
                                    figure=[("combined with NBA team: " if c else "") + (_short_usd(v) if pd.notna(v) else "not published")
                                            for v, c in zip(_fig, _combined)])
            st.altair_chart(
                alt.Chart(chart_df).mark_circle(opacity=0.85, stroke="#2b3750", strokeWidth=1).encode(
                    x=alt.X("when:T", title=None),
                    y=alt.Y("team:N", title=None, sort=sorted(chart_df["team"].unique())),
                    size=alt.Size("size:Q", legend=None, scale=alt.Scale(range=[70, 1300])),
                    color=alt.Color("label:N", title=None, scale=alt.Scale(domain=["Confirmed", "Reported", "Rumor"],
                                                                         range=["#7fe3a8", "#e2b354", "#ff9d94"])),
                    tooltip=[alt.Tooltip("date:N", title="Date"), alt.Tooltip("team:N", title="Team"), alt.Tooltip("buyer:N", title="Buyer"),
                             alt.Tooltip("deal_type:N", title="Kind"), alt.Tooltip("figure:N", title="Valuation or price"),
                             alt.Tooltip("label:N", title="Label")]).properties(height=max(220, 30 * chart_df["team"].nunique())),
                use_container_width=True)
            st.caption("Each dot is one deal. Bigger dots are bigger published valuations or prices; the smallest dots published no figure.")
            rev_tbl = data.get("team_revenue", pd.DataFrame())
            cards = ""
            for _, d in shown.sort_values("date", ascending=False).iterrows():
                facts = []
                if pd.notna(d["stake_pct"]):
                    facts.append(f'<span class="k">Stake</span> <b>{d["stake_pct"]:g}%</b>')
                if pd.notna(d["price_usd"]):
                    facts.append(f'<span class="k">Price</span> <b>{_short_usd(d["price_usd"])}</b>')
                if pd.notna(d["implied_valuation_usd"]):
                    basis = f' ({d["valuation_basis"]})' if isinstance(d["valuation_basis"], str) and d["valuation_basis"] != "not stated" else ""
                    facts.append(f'<span class="k">Team valued at</span> <b>{_short_usd(d["implied_valuation_usd"])}</b>{basis}')
                if isinstance(d["control"], str) and d["control"] in ("yes", "no"):
                    facts.append(f'<span class="k">Control</span> <b>{"Yes" if d["control"] == "yes" else "No"}</b>')
                combined = d.get("scope") == "combined with NBA team"
                dm = None if combined else deal_multiple(
                    d["team_id"], d["date"], d["implied_valuation_usd"] if pd.notna(d["implied_valuation_usd"]) else
                    (d["price_usd"] if d["deal_type"] == "full sale" else None), rev_tbl)
                mult = (f'<div class="w">⚠️ ESTIMATE: about <b>{dm["multiple"]:.1f}x revenue</b>'
                        + (" if the reported price holds" if d["label"] == "Rumor" else "") + f'. {dm["method"]} '
                        f'(<a href="{dm["revenue_source"]}" target="_blank">revenue source</a>)</div>') if dm else ""
                who = f'{d["buyer"]}' + (f' <span class="sub">from {d["seller"]}</span>' if isinstance(d["seller"], str) and d["seller"] else "")
                co = f'<div class="w"><span class="k">Co-investors</span> {d["co_investors"]}</div>' if isinstance(d["co_investors"], str) and d["co_investors"] else ""
                note = f'<div class="w">{d["note"]}</div>' if isinstance(d["note"], str) and d["note"] else ""
                cards += (f'<div class="rise-item lab-{d["label"]}"><div class="m">{d["date"]} · {d["team"]}</div>'
                          f'<div class="t">{who}</div>'
                          f'<div class="p"><span class="rise-pill">{d["deal_type"]}</span> <span class="rise-pill">{d["status"]}</span>'
                          + (' <span class="rise-pill">figures include the NBA team</span>' if combined else "") + '</div>'
                          + (f'<div class="f">{" &nbsp;·&nbsp; ".join(facts)}</div>' if facts else "") + co + mult + note
                          + f'<div class="m">{label_tier(d)} · <a href="{d["source_url"]}" target="_blank">source</a></div></div>')
            st.markdown(f'<div class="rise-items">{cards}</div>'.replace("$", "&#36;"), unsafe_allow_html=True)
            export_button(shown.drop(columns=["team"]), "transactions")


if PAGE == "Multiples":
    mult = revenue_multiples(data["valuations"], data.get("team_revenue", pd.DataFrame()), data["teams"])
    explain("How many times its yearly revenue each team is valued at. Team finances are private, so both numbers are an outlet's "
            "published estimate (Sportico or Forbes). RISE only does the division, which makes every multiple here an <b>ESTIMATE</b>. "
            f"<b>Method:</b> {MULT_METHOD}")
    if mult.empty:
        st.info("No team has both a published valuation and a published revenue figure yet.")
    else:
        m1, m2 = st.columns([1, 3])
        yr = m1.selectbox("List year", sorted(mult["year"].unique(), reverse=True), key="mult_year")
        outlets = sorted(mult[mult["year"] == yr]["outlet"].unique(), reverse=True)
        ol = m2.radio("Outlet", outlets, horizontal=True, key="mult_outlet")
        cur = mult[(mult["year"] == yr) & (mult["outlet"] == ol)].sort_values("multiple", ascending=False)
        med = cur["multiple"].median()
        metric_row([("Typical multiple (median)", f"{med:.1f}x"), ("Highest", f"{cur['multiple'].max():.1f}x"),
                    ("Lowest", f"{cur['multiple'].min():.1f}x"), ("Teams", f"{len(cur)}")])
        st.caption(f"⚠️ ESTIMATE · {ol} {yr} list: valuation ÷ revenue for the {yr - 1} season. A high multiple means buyers are paying "
                   "for expected growth, not current revenue.")
        st.markdown('<div class="rise-panel wide">' + _bar_rows(
            cur, "multiple", lambda r: f'{badge(r["team_id"], r["team"], 26)} {r["team"]}', lambda r: f'{r["multiple"]:.1f}x',
            lambda r: (f'<a href="{r["value_source"]}" target="_blank">{_short_usd(r["value_usd"])}</a> ÷ '
                       f'<a href="{r["revenue_source"]}" target="_blank">{_short_usd(r["revenue_usd"])}</a>')) + '</div>',
            unsafe_allow_html=True)
        st.caption("Each row links to both published numbers: valuation ÷ revenue.")
        both = mult[mult["year"] == yr].pivot_table(index="team", columns="outlet", values="multiple")
        if both.shape[1] > 1:
            st.markdown("#### Where the outlets disagree")
            explain("The same team in the same year, by each outlet's own numbers. A wide gap means the multiple depends heavily on whose "
                    "revenue estimate you believe.")
            both = both.dropna()
            both["_gap"] = both.max(axis=1) - both.min(axis=1)
            st.markdown('<div class="rise-items">' + "".join(
                f'<div class="rise-item"><div class="t">{t}</div><div class="f">'
                + " &nbsp;·&nbsp; ".join(f'<span class="k">{c}</span> <b>{r[c]:.1f}x</b>' for c in both.columns if c != "_gap")
                + f'</div><div class="m">⚠️ ESTIMATE · gap of {r["_gap"]:.1f}x</div></div>'
                for t, r in both.sort_values("_gap", ascending=False).head(6).iterrows()) + '</div>', unsafe_allow_html=True)
        st.markdown("#### How multiples have moved")
        trend = mult.groupby(["year", "outlet"])["multiple"].median().reset_index()
        st.altair_chart(alt.Chart(trend).mark_line(point=True).encode(
            x=alt.X("year:O", title="List year"), y=alt.Y("multiple:Q", title="Typical multiple (median), x revenue"),
            color=alt.Color("outlet:N", title=None, scale=alt.Scale(range=["#b9d1f0", "#e2b354"])),
            tooltip=["year", "outlet", alt.Tooltip("multiple:Q", format=".1f")]).properties(height=260), use_container_width=True)
        lg = data.get("team_revenue", pd.DataFrame())
        lg = lg[lg["team_id"].isna()] if not lg.empty else lg
        if not lg.empty:
            st.markdown("#### League-wide revenue, as published")
            st.markdown('<div class="rise-items">' + "".join(
                f'<div class="rise-item"><div class="t">{_short_usd(r["revenue_usd"])}</div><div class="w">{r["note"]}</div>'
                f'<div class="m">{label_tier(r)} · <a href="{r["source_url"]}" target="_blank">source</a></div></div>'
                for _, r in lg.sort_values("year", ascending=False).iterrows()) + '</div>'.replace("$", "&#36;"), unsafe_allow_html=True)
        st.caption("What is missing: profit. No outlet RISE can read publishes operating income per team, so RISE shows none.")
        export_button(mult, "revenue_multiples")


def _short_n(v) -> str:
    """3,310,000 -> 3.3M; 434,400 -> 434K; small numbers in full."""
    v = float(v)
    return f"{v / 1e6:.1f}M" if v >= 1e6 else (f"{v / 1e3:.0f}K" if v >= 1e4 else f"{v:,.0f}")


if PAGE == "Renewal pack":
    explain(("One page a team can hand a sponsor at renewal time. This public version shows crowds and national TV audiences, each with "
             "its source." if WEB_LIMITED else
             "One page a team can hand a sponsor at renewal time: crowds, TV audiences, fan interest and news coverage, each with its source.")
            + " It uses public numbers only. A team would add its own private figures (impressions, sales, hospitality) beside it.")
    r1, r2 = st.columns(2)
    rp_team = r1.selectbox("Team", sorted(data["teams"]["name"]), key="rp_team",
                           index=sorted(data["teams"]["name"]).index("Chicago Sky" if IS_WEB else "Indiana Fever")
                           if {"Indiana Fever", "Chicago Sky"} <= set(data["teams"]["name"]) else 0)
    rp_tid = data["teams"][data["teams"]["name"] == rp_team].iloc[0]["id"]
    _rp_deals = data["deals"][~data["deals"]["id"].isin(WEB_HOLD["deals"])] if WEB_LIMITED else data["deals"]
    rp_partners = sorted(_rp_deals[_rp_deals["team_id"] == rp_tid]["partner"].unique())
    rp_partner = r2.selectbox("Prepared for", ["No specific partner"] + rp_partners, key="rp_partner")
    _gpath = DATA_DIR / "games.csv"
    _games = pd.read_csv(_gpath, dtype={"date": str}) if _gpath.exists() else pd.DataFrame()
    _edirs = [Path.home() / "rise" / "data", DATA_DIR / "model"]
    _edir = next((d for d in _edirs if (d / "fan_estimates.csv").exists() and (d / "fan_model_report.json").exists()), None)
    _est = pd.read_csv(_edir / "fan_estimates.csv") if _edir else None
    _mrep = json.loads((_edir / "fan_model_report.json").read_text()) if _edir else None
    if WEB_LIMITED:      # the public page shows crowds and TV audiences only: no fan interest, no news, no players
        pack = renewal_pack(rp_tid, {**data, "fan_interest": data["fan_interest"].iloc[0:0], "athletes": data["athletes"].iloc[0:0]}, _games)
        pack["gate_prev"] = {}
    else:
        pack = renewal_pack(rp_tid, data, _games, news_tape(data["news_items"]) if not data["news_items"].empty else None, _est, _mrep)
    g, v, m, n = pack["gate"], pack["views"], pack["momentum"], pack["news"]

    st.markdown(f'<div class="rise-head"><div>{badge(rp_tid, rp_team, 64)}</div><div><div class="name">{rp_team}</div>'
                f'<div class="meta">Sponsor renewal pack'
                + (f' · prepared for <b>{rp_partner}</b>' if rp_partner != "No specific partner" else "")
                + f' · {pack["prepared"]}</div></div></div>', unsafe_allow_html=True)
    metric_row([("Average home crowd", f'{g["average"]:,.0f}' if g else None),
                ("Seats filled (ESTIMATE)", f'{g["fill_pct"]:.0f}%' if g.get("fill_pct") else None),
                ("Biggest TV audience", _short_n(pack["tv"]["avg_viewers"].iloc[0]) if not pack["tv"].empty else None),
                ("Page views a day", f'{v["avg_30"]:,.0f}' if v else None),
                ("Headlines, last 90 days", f'{n["count"]}' if n and n["count"] else None)])

    if rp_partner != "No specific partner":
        pd_ = data["deals"][(data["deals"]["team_id"] == rp_tid) & (data["deals"]["partner"] == rp_partner)].iloc[0]
        since = f' since {pd_["start_date"][:7]}' if isinstance(pd_["start_date"], str) and pd_["start_date"] else ""
        st.markdown(f'<div class="rise-items"><div class="rise-item lab-{pd_["label"]}"><div class="t">{rp_partner}</div>'
                    f'<div class="p"><span class="rise-pill">{pd_["deal_type"]}</span> <span class="rise-pill">{pd_["industry"]}</span></div>'
                    f'<div class="w">On record as a partner{since}. {pd_["note"] if isinstance(pd_["note"], str) else ""}</div>'
                    f'<div class="m">{label_tier(pd_)} · <a href="{pd_["source_url"]}" target="_blank">source</a></div></div></div>'.replace("$", "&#36;"),
                    unsafe_allow_html=True)

    st.markdown("#### Crowds")
    if not g:
        st.info("No announced attendance on record for this team yet.")
    else:
        prev = pack["gate_prev"]
        chg = f' That is {100 * (g["average"] / prev["average"] - 1):+.0f}% on {prev["season"]} (average {prev["average"]:,.0f}).' if prev else ""
        _others = "".join(f' {k} game(s) at {v} averaged {avg:,.0f}.' for v, k, avg in g.get("other_venues", []))
        fill = (f' At {g["venue"]}, {g["main_games"]} games averaged {g["main_average"]:,.0f}, about {g["fill_pct"]:.0f}% of its '
                f'{g["capacity"]:,.0f} seats (⚠️ ESTIMATE: average crowd there ÷ <a href="{g["capacity_source"]}" target="_blank">published capacity</a>).'
                + _others) if g.get("fill_pct") else _others
        explain(f'<b>{g["total"]:,}</b> people came to {g["games"]} regular-season home games in {g["season"]}, an average of '
                f'<b>{g["average"]:,.0f}</b>.{chg} The biggest crowd was {g["biggest"]:,} on {g["biggest_date"]} against {g["biggest_opponent"]}.{fill}')
        pg = g["per_game"].assign(game=lambda d: d["date"].str[5:] + " v " + d["opponent"])
        st.altair_chart(alt.Chart(pg).mark_bar(color="#e2b354").encode(
            x=alt.X("game:N", sort=list(pg["game"]), title=None, axis=alt.Axis(labelAngle=-60)),
            y=alt.Y("attendance:Q", title="Announced attendance"), tooltip=["date", "opponent", alt.Tooltip("attendance:Q", format=",")])
            .properties(height=260), use_container_width=True)
        st.caption(f'📰 Reported · Reference · announced attendance as listed on the team\'s Wikipedia season page · [source]({g["source_url"]})')

    st.markdown("#### On national TV")
    if pack["tv"].empty:
        st.info("No published TV audience on record for a game involving this team.")
    else:
        st.markdown('<div class="rise-items">' + "".join(
            f'<div class="rise-item"><div class="t">{_short_n(x["avg_viewers"])} viewers</div><div class="w">{x["event"]} · {x["network"]}</div>'
            f'<div class="m">{label_tier(x)} · <a href="{x["source_url"]}" target="_blank">source</a></div></div>'
            for _, x in pack["tv"].head(6).iterrows()) + '</div>', unsafe_allow_html=True)

    if not WEB_LIMITED:
        st.markdown("#### Fan interest")
        if not v:
            st.info("No page-view history on record for this team.")
        else:
            chg = f', {100 * (v["avg_30"] / v["prev_30"] - 1):+.0f}% on the 30 days before' if v.get("prev_30") else ""
            explain(f'People opened the team\'s Wikipedia page about <b>{v["avg_30"]:,.0f}</b> times a day over the 30 days to {v["through"]}{chg}. '
                    f'That ranks <b>{v["rank"]} of {v["of"]}</b> teams. Page views are a free, neutral measure of how many people are looking a team up.')
            st.altair_chart(alt.Chart(v["series"].assign(day=pd.to_datetime(v["series"]["date"]))).mark_line(color="#e2b354").encode(
                x=alt.X("day:T", title=None), y=alt.Y("value:Q", title="Wikipedia page views a day"),
                tooltip=[alt.Tooltip("date:N"), alt.Tooltip("value:Q", format=",")]).properties(height=220), use_container_width=True)
            st.caption(f'✅ Confirmed · Official · Wikimedia page-view counts · [source]({v["source_url"]})')
        if m:
            arrow = "about the same as" if abs(m["change_pct"]) < 3 else ("up on" if m["change_pct"] > 0 else "down on")
            st.markdown(f'<div class="rise-est-banner"><span class="tag">ESTIMATE</span><span class="tag c{m["confidence"]}">Confidence: {m["confidence"]}</span>'
                        f'<span class="t"><b>Fan momentum.</b> For the 7 days after {m["through"]}, RISE\'s model expects {m["low"]:,.0f} to {m["high"]:,.0f} '
                        f'page views a day, {arrow} last week\'s {m["last"]:,.0f}. In testing, the model beat a simple guess in '
                        f'{m["months_won"]} of {m["months"]} months. It is an estimate, not a promise.</span></div>', unsafe_allow_html=True)

        st.markdown("#### In the news")
        if not n or not n["count"]:
            st.info("No headlines naming this team in the last 90 days.")
        else:
            explain(f'<b>{n["count"]}</b> headlines named the team in the last 90 days, across {n["outlets"]} outlets. '
                    f'Business stories among them: <b>{n["business"]}</b>. RISE counts headlines only; it does not measure reach.')
            if not n["top"].empty:
                tape_cards(n["top"])

        if not pack["players"].empty:
            st.markdown("#### Players")
            st.markdown('<div class="rise-items">' + "".join(
                f'<div class="rise-item"><div class="t">{x["name"]}</div><div class="f"><span class="k">Published followers</span> <b>{_short_n(x["social_followers"])}</b></div>'
                f'<div class="m">{label_tier(x)} · <a href="{x["source_url"]}" target="_blank">source</a></div></div>'
                for _, x in pack["players"].head(6).iterrows()) + '</div>', unsafe_allow_html=True)

    st.markdown("#### What this pack leaves out")
    st.caption("Anything only the team knows: impressions and reach for this partner's assets, ticket revenue, hospitality use, sales the "
               "partner made. RISE holds no private data. Local TV and streaming audiences are not published, so they are not here either.")
    if not WEB_LIMITED:
        rp_report = renewal_to_report(pack, "" if rp_partner == "No specific partner" else rp_partner)
        d1, d2 = st.columns(2)
        try:
            d1.download_button("Download the pack (one-page PDF)", reports.to_pdf(rp_report), file_name=f"rise-renewal-{rp_tid.lower()}.pdf",
                               mime="application/pdf", key="rp_pdf")
        except Exception as e:  # noqa: BLE001
            d1.warning(f"The PDF could not be made: {e}")
        d2.download_button("Download as text", reports.to_markdown(rp_report), file_name=f"rise-renewal-{rp_tid.lower()}.md", key="rp_md")


if PAGE == "Trust":
    _gp = DATA_DIR / "games.csv"
    tr = trust_summary(trust_facts(data, pd.read_csv(_gp) if _gp.exists() else None))
    explain("How solid RISE's data is, counted from the data itself. Every fact carries a label that says how sure it is, a link to "
            "where it came from, and an as-of date. Nothing on this page is a claim RISE makes about itself; it is a count.")
    metric_row([("Researched facts", f'{tr["facts"]:,}'), ("With a source link", f'{100 * tr["with_source"] / max(tr["facts"], 1):.0f}%'),
                ("Different publishers", f'{tr["publishers"]:,}'),
                ("Dated in the last 90 days", f'{tr["checked_90"]:.0f}%' if tr["checked_90"] is not None else None),
                ("Collected automatically", f'{tr["bulk_rows"]:,}')])
    st.caption("Researched facts are deals, owners, valuations and the like, each found and checked one at a time. The automatic rows are "
               "daily page-view counts, news headlines and game dates, counted separately so they do not flatter the totals.")

    def _pct_text(v) -> str:
        return "under 1" if 0 < v < 0.5 else f"{v:.0f}"

    def _segbar(parts, colors):
        segs = "".join(f'<div style="width:{p["pct"]:.2f}%;background:{colors.get(p["name"], "#5a6c93")}" title="{p["name"]}: {p["count"]:,}"></div>'
                       for p in parts if p["count"])
        keys = " ".join(f'<span><i style="background:{colors.get(p["name"], "#5a6c93")}"></i>{p["name"]} <b>{_pct_text(p["pct"])}%</b> ({p["count"]:,})</span>'
                        for p in parts if p["count"])
        return f'<div class="rise-seg">{segs}</div><div class="rise-segkey">{keys}</div>'

    LAB_COL = {"Confirmed": "#7fe3a8", "Reported": "#e2b354", "Rumor": "#ff9d94", "ESTIMATE": "#b9d1f0"}
    st.markdown("#### How sure is each fact?")
    st.markdown(f'<div class="rise-panel" style="padding:1rem 1.2rem">{_segbar(tr["labels"], LAB_COL)}</div>', unsafe_allow_html=True)
    st.markdown('<div class="rise-items">'
                '<div class="rise-item lab-Confirmed"><div class="t">✅ Confirmed</div><div class="w">Announced by someone party to it (a team, league, '
                'brand or buyer), or in an official filing or data feed.</div></div>'
                '<div class="rise-item lab-Reported"><div class="t">📰 Reported</div><div class="w">A named outlet reports it as done or agreed, or '
                'publishes the figure, without on-record confirmation. Outlet estimates of value and revenue sit here.</div></div>'
                '<div class="rise-item lab-Rumor"><div class="t">💬 Rumor</div><div class="w">Named outlets report talks or a deal being close. '
                'Nothing is agreed or announced. Shown so you can see it coming, never as a fact.</div></div>'
                '<div class="rise-item"><div class="t">⚠️ ESTIMATE</div><div class="w">RISE’s own arithmetic or model, never stored as a fact. '
                'The method is shown beside every one.</div></div></div>', unsafe_allow_html=True)
    st.caption("A fact takes the label of its weakest part: a confirmed sale with a price that was only reported is labeled Reported.")

    st.markdown("#### Where does it come from?")
    TIER_COL = {"Official": "#7fe3a8", "News": "#e2b354", "Research": "#b9d1f0", "Reference": "#9aa6c0"}
    st.markdown(f'<div class="rise-panel" style="padding:1rem 1.2rem">{_segbar(tr["tiers"], TIER_COL)}</div>', unsafe_allow_html=True)
    st.caption("Official = press releases, filings and government data. News = news outlets and trade press. Research = research firms and "
               "outlet data files. Reference = encyclopedias. Most of women's sports business is only ever reported in the press, and this bar shows it.")
    top = tr["top_publishers"]
    st.markdown('<div class="rise-panel wide">' + "".join(
        f'<div class="rise-rank"><div class="l">{p}</div><div class="track"><div class="fill" style="width:{100 * c / top[0][1]:.1f}%"></div></div>'
        f'<div class="v">{c:,}</div><div class="x">facts</div></div>' for p, c in top) + '</div>', unsafe_allow_html=True)
    st.caption(f'The ten publishers behind the most facts, out of {tr["publishers"]:,}. No single publisher is behind more than '
               f'{100 * top[0][1] / max(tr["facts"], 1):.0f}% of them.')

    st.markdown("#### How current is it?")
    st.caption("Each fact has an as-of date: the day it was published or last checked. Newest and oldest are shown for each kind of fact.")
    rows_html = ""
    for r in tr["by_table"]:
        parts = [{"name": l, "count": r[l], "pct": 100 * r[l] / max(r["rows"], 1)} for l in LABEL_BADGE if r[l]]
        segs = "".join(f'<div style="width:{p["pct"]:.2f}%;background:{LAB_COL[p["name"]]}" title="{p["name"]}: {p["count"]:,}"></div>' for p in parts)
        rows_html += (f'<div class="rise-trust"><div class="l">{r["name"]}' + (' <span class="k">automatic</span>' if r["bulk"] else "") + '</div>'
                      f'<div class="v">{r["rows"]:,}</div><div class="rise-seg slim">{segs}</div>'
                      f'<div class="d">{r["last_checked"] or "not dated"}<span>newest</span></div>'
                      f'<div class="d">{r["oldest_check"] or "not dated"}<span>oldest</span></div></div>')
    st.markdown(f'<div class="rise-panel">{rows_html}</div>', unsafe_allow_html=True)

    st.markdown("#### What RISE calculates itself")
    _edirs = [Path.home() / "rise" / "data", DATA_DIR / "model"]
    _edir = next((d for d in _edirs if (d / "fan_model_report.json").exists()), None)
    _mr = json.loads((_edir / "fan_model_report.json").read_text()) if _edir else {}
    _mm = revenue_multiples(data["valuations"], data.get("team_revenue", pd.DataFrame()), data["teams"])
    fm = (f'Tested month by month against a simple guess: better in {_mr.get("months_won")} of {len(_mr.get("by_month", []))} months. '
          f'Confidence: <b>{_mr.get("confidence", "Low")}</b>.') if _mr.get("by_month") else "Confidence is shown on the Estimates page."
    st.markdown('<div class="rise-items">'
                f'<div class="rise-item"><div class="t">Revenue multiples</div><div class="w">{len(_mm)} multiples. {MULT_METHOD}</div>'
                '<div class="m">⚠️ ESTIMATE · both inputs are an outlet’s published numbers</div></div>'
                + ("" if WEB_LIMITED else (
                f'<div class="rise-item"><div class="t">Fan momentum</div><div class="w">A model’s range for next week’s page views, from page-view '
                f'history and the game calendar. {fm}</div><div class="m">⚠️ ESTIMATE · always shown as a range</div></div>'))
                + '<div class="rise-item"><div class="t">Category whitespace</div><div class="w">“None on record” means no public announcement was found, '
                'not that a category is open. Each team carries a coverage rating.</div><div class="m">⚠️ ESTIMATE</div></div>'
                '<div class="rise-item"><div class="t">Seats filled</div><div class="w">Average announced crowd ÷ published arena capacity.</div>'
                '<div class="m">⚠️ ESTIMATE</div></div>'
                '<div class="rise-item"><div class="t">Athlete value</div><div class="w">Always a range from published comparisons, never a single '
                '“true worth” number.</div><div class="m">⚠️ ESTIMATE</div></div></div>', unsafe_allow_html=True)

    st.markdown("#### The rules RISE follows")
    st.markdown('<div class="rise-items">'
                '<div class="rise-item"><div class="t">No source, no entry</div><div class="w">A row without a source link and a label is refused '
                'when the data loads. This is checked by the software, not by habit.</div></div>'
                '<div class="rise-item"><div class="t">A blank stays blank</div><div class="w">If a price, stake or date was not published, it is left '
                'empty. RISE never fills a gap with a guess.</div></div>'
                '<div class="rise-item"><div class="t">Public information only</div><div class="w">No paywalls, no logins, no private documents, no '
                'personal contact details.</div></div>'
                '<div class="rise-item"><div class="t">Respect for publishers</div><div class="w">Sites whose terms forbid automatic collection are '
                'never collected from automatically. From news feeds RISE takes the headline, date and link only, and always links back.</div></div>'
                '<div class="rise-item"><div class="t">No game statistics</div><div class="w">RISE tracks the business: deals, owners, value, crowds '
                'and audiences. It holds no scores or player statistics.</div></div>'
                '<div class="rise-item"><div class="t">Data, not advice</div><div class="w">RISE reports what is on the public record. It does not tell '
                'anyone what to buy, sell or sign.</div></div></div>', unsafe_allow_html=True)

    st.markdown("#### What RISE does not have")
    st.caption("Team profit and loss (no source publishes it). Prices for most sponsorship deals (almost none are disclosed). Complete sponsor "
               "lists per team (only announced partners). Local TV and streaming audiences. Ticket prices. Anything from before 2023 for "
               "revenue, and any league other than the WNBA so far.")
    _log = Path.home() / "rise" / "logs" / "refresh.csv"
    if _log.exists() and not IS_WEB:
        try:
            lg = pd.read_csv(_log).tail(6)
            st.markdown("#### Last automatic refresh on this computer")
            st.markdown('<div class="rise-items">' + "".join(
                f'<div class="rise-item lab-{"Confirmed" if x["result"] == "ok" else "Rumor"}"><div class="t">{str(x["job"]).capitalize()}</div>'
                f'<div class="w">{x["message"]}</div><div class="m">{x["time"]} · {x["result"]}</div></div>' for _, x in lg.iterrows())
                + '</div>', unsafe_allow_html=True)
        except Exception:  # noqa: BLE001
            pass


if PAGE == "Events":
    eb = view.get("event_bids", pd.DataFrame())
    explain("Who is putting money behind major women's sports events, bids and venues: cities, governments, host committees and "
            "companies. Each line is a published commitment with its source. A blank amount means none was published.")
    if eb.empty:
        st.info("No event or venue spending on record yet.")
    else:
        e1, e2, e3 = st.columns(3)
        ev_sel = e1.multiselect("Event or venue", sorted(eb["event"].unique()), key="ev_event")
        who_sel = e2.multiselect("Who is spending", sorted(eb["who_type"].unique()), key="ev_who")
        amt_only = e3.checkbox("Only lines with a published amount", key="ev_amt")
        shown = eb
        if ev_sel:
            shown = shown[shown["event"].isin(ev_sel)]
        if who_sel:
            shown = shown[shown["who_type"].isin(who_sel)]
        if amt_only:
            shown = shown[shown["amount_usd"].notna()]
        metric_row([("Commitments on record", f"{len(shown)}"), ("With a published dollar amount", f'{int(shown["amount_usd"].notna().sum())}'),
                    ("Published dollars, added up", _short_usd(shown["amount_usd"].sum()) if shown["amount_usd"].notna().any() else None),
                    ("Events and venues", f'{shown["event"].nunique()}')])
        st.caption("The total adds only lines that published a US dollar figure. Lines can overlap (a city's share inside a project total), "
                   "so read it as a rough size, not an audited sum.")
        big = shown.dropna(subset=["amount_usd"]).sort_values("amount_usd", ascending=False).head(10)
        if not big.empty:
            st.markdown("#### Biggest published commitments")
            st.markdown('<div class="rise-panel wide">' + _bar_rows(
                big, "amount_usd", lambda r: _html.escape(str(r["who"]))[:34], lambda r: _short_usd(r["amount_usd"]),
                lambda r: f'<a href="{r["source_url"]}" target="_blank">{_html.escape(str(r["event"]))[:26]}</a>') + '</div>', unsafe_allow_html=True)
        st.markdown("#### Every commitment")
        cards = ""
        for _, d in shown.sort_values(["event_year", "event"], na_position="last").iterrows():
            amt = (f'<span class="k">Amount</span> <b>{_short_usd(d["amount_usd"])}</b>' if pd.notna(d["amount_usd"])
                   else (f'<span class="k">Amount</span> <b>{_html.escape(d["amount_text"])}</b>' if isinstance(d["amount_text"], str) and d["amount_text"] else ""))
            yr = f' · {int(d["event_year"])}' if pd.notna(d["event_year"]) else ""
            place = f' · {d["place"]}' if isinstance(d["place"], str) and d["place"] else ""
            cards += (f'<div class="rise-item lab-{d["label"]}"><div class="m">{_html.escape(str(d["event"]))}{yr}{place}</div>'
                      f'<div class="t">{_html.escape(str(d["who"]))}</div>'
                      f'<div class="p"><span class="rise-pill">{d["who_type"]}</span> <span class="rise-pill">{d["status"]}</span></div>'
                      f'<div class="w">{_html.escape(str(d["what"]))}</div>' + (f'<div class="f">{amt}</div>' if amt else "")
                      + f'<div class="m">{label_tier(d)} · <a href="{d["source_url"]}" target="_blank">source</a></div></div>')
        st.markdown(f'<div class="rise-items">{cards}</div>'.replace("$", "&#36;"), unsafe_allow_html=True)

        st.markdown("#### Outreach ideas")
        st.markdown('<div class="rise-est-banner"><span class="tag">ESTIMATE</span><span class="t">These are ideas, not facts. Each one joins two '
                    'things RISE can source: a place that is spending on an event, and an athlete with a published tie to that place. '
                    'RISE has no information on anyone’s availability, interest or travel, and does not track people.</span></div>',
                    unsafe_allow_html=True)
        ties = data["athlete_city_ties"].merge(data["athletes"][["id", "name"]].rename(columns={"id": "athlete_id"}), on="athlete_id")
        ideas = ""
        for place, grp in shown[shown["place"].notna()].groupby("place"):
            hit = ties[ties["city"].map(lambda c: isinstance(c, str) and (c.lower() in place.lower() or place.lower() in c.lower()))]
            if hit.empty:
                continue
            people = "; ".join(f'<a href="{r["source_url"]}" target="_blank">{r["name"]}</a> <span class="k">{r["tie_type"]}</span>'
                               for _, r in hit.drop_duplicates(["name", "tie_type"]).head(6).iterrows())
            ideas += (f'<div class="rise-item"><div class="t">{place}</div><div class="w">Spending on: {", ".join(sorted(grp["event"].unique())[:3])}.</div>'
                      f'<div class="w"><span class="k">Athletes with a published tie here</span> {people}</div>'
                      f'<div class="m">⚠️ ESTIMATE · an idea built from two sourced facts</div></div>')
        st.markdown(f'<div class="rise-items">{ideas}</div>' if ideas else "", unsafe_allow_html=True)
        if not ideas:
            st.caption("No athlete in RISE has a published tie to these places yet.")
        export_button(shown, "event_bids")


if PAGE == "Estimates":
    _est_dirs = [Path.home() / "rise" / "data", DATA_DIR / "model"]
    _est_dir = next((d for d in _est_dirs if (d / "fan_estimates.csv").exists() and (d / "fan_model_report.json").exists()), None)
    if _est_dir is None:
        st.info("No model estimates yet. They appear here after the model has been trained on this computer.")
    else:
        est = pd.read_csv(_est_dir / "fan_estimates.csv")
        rep = json.loads((_est_dir / "fan_model_report.json").read_text())
        conf = rep.get("confidence", "Low")
        base = rep["models"]["simple guess: same as last week"]
        mine = rep["models"][rep["chosen"]]
        explain("<b>The question:</b> over the next 7 days, will this team or athlete be looked up on Wikipedia more or less than in the "
                "last 7 days? A computer model answers from the page-view history and the game calendar. Every number on this page is an "
                "<b>ESTIMATE</b>, never a fact.")
        # the wording is built from this report's own test results, never assumed
        _names = {"typical_error": "typical miss", "big_misses": "big misses", "direction": "direction"}
        _beats = rep.get("beats_simple_guess")
        if not isinstance(_beats, dict):
            _beats = {"typical_error": mine["typical_error_pct"] < base["typical_error_pct"],
                      "big_misses": mine["big_miss_pct"] < base["big_miss_pct"],
                      "direction": mine["direction_right_pct"] > base["direction_right_pct"]}
        _won = [_names[k] for k in _names if _beats.get(k)]
        _lost = [_names[k] for k in _names if not _beats.get(k)]
        if not _won:
            _result = "the model did <b>not</b> beat the simple guess (next week will look like last week) on any measure."
        elif not _lost:
            _gap = 100 * (1 - mine["typical_error_pct"] / base["typical_error_pct"])
            _result = (f"the model beat the simple guess (next week will look like last week) on all three measures; its typical miss "
                       f"was {_gap:.0f}% smaller.")
        else:
            _result = (f"the model beat the simple guess (next week will look like last week) only on <b>{' and '.join(_won)}</b>. "
                       f"It was <b>worse</b> on {' and '.join(_lost)}.")
        conf_text = f"In testing, {_result}" + (" Treat these as a rough indication only." if conf == "Low" else "")
        _live = _est_dir == _est_dirs[0]
        st.markdown(f'<div class="rise-est-banner"><span class="tag">ESTIMATE</span><span class="tag c{conf}">Confidence: {conf}</span>'
                    f'<span class="t">{conf_text}</span></div>', unsafe_allow_html=True)
        st.caption((f"Showing the model trained on this computer on {rep['trained_on']}, with data through {rep['data']['last_day']}."
                    if _live else
                    f"Model trained {rep['trained_on']}, with data through {rep['data']['last_day']}."))
        e1, e2 = st.columns([1.2, 2.5])
        kind = e1.radio("Show", ["Teams", "Athletes"], horizontal=True, key="est_kind")
        order = e2.radio("Order by", ["Biggest expected rise", "Biggest expected fall", "Most looked up"], horizontal=True, key="est_order")
        show_e = est[est["kind"] == ("team" if kind == "Teams" else "athlete")]
        show_e = show_e.sort_values({"Biggest expected rise": "estimate_change_pct", "Biggest expected fall": "estimate_change_pct",
                                     "Most looked up": "last_7_day_avg"}[order], ascending=order == "Biggest expected fall")
        st.caption(f"Estimates for the 7 days after {est['data_through'].iloc[0]}. The gold bar is the model's range: in testing, "
                   "4 out of 5 real results fell inside a range this wide. The white line is last week's daily average.")
        top = float(show_e["estimate_high"].max()) or 1.0
        rows_html = ""
        for _, r in show_e.iterrows():
            lo, hi, mid, last = (100 * r[c] / top for c in ("estimate_low", "estimate_high", "estimate_next_7_day_avg", "last_7_day_avg"))
            chg = r["estimate_change_pct"]
            arrow = "▲" if chg > 0 else "▼"
            rows_html += (f'<div class="rise-est"><div class="l">{r["entity"]}</div>'
                          f'<div class="track"><div class="rng" style="left:{lo:.1f}%;width:{max(hi - lo, 1):.1f}%"></div>'
                          f'<div class="mid" style="left:{mid:.1f}%"></div><div class="last" style="left:{min(last, 100):.1f}%"></div></div>'
                          f'<div class="v">{r["last_7_day_avg"]:,.0f}<span>last week, per day</span></div>'
                          f'<div class="v">{r["estimate_low"]:,.0f} to {r["estimate_high"]:,.0f}<span>ESTIMATE, per day</span></div>'
                          f'<div class="x" style="color:{"#7fe3a8" if chg > 0 else "#ff9d94"}">{arrow} {abs(chg):.0f}%</div></div>')
        st.markdown(f'<div class="rise-panel">{rows_html}</div>', unsafe_allow_html=True)

        st.markdown("#### How accurate is it?")
        explain(f"The model was tested on {mine['weeks_tested']:,} past weeks it had not seen, starting {rep['data']['test_from']}. "
                "It is compared with the simplest possible guess: next week will look like last week.")

        def _acc(title, what, a, b, lower_is_better=True):
            better = (b < a) if lower_is_better else (b > a)
            return (f'<div class="rise-item"><div class="t">{title}</div><div class="w">{what}</div>'
                    f'<div class="f"><span class="k">Simple guess</span> <b>{a:.0f}%</b> &nbsp;·&nbsp; <span class="k">Model</span> <b>{b:.0f}%</b></div>'
                    f'<div class="m">{"✅ Model is better" if better else "⚠️ Model is not better"}</div></div>')
        st.markdown('<div class="rise-items">'
                    + _acc("Typical miss", "Half of all estimates were off by less than this.", base["typical_error_pct"], mine["typical_error_pct"])
                    + _acc("Big misses", "One estimate in ten was off by more than this.", base["big_miss_pct"], mine["big_miss_pct"])
                    + _acc("Direction right", "On weeks that moved 10% or more, how often up or down was called correctly. "
                           "The simple guess here is always picking the more common direction.",
                           base["direction_right_pct"], mine["direction_right_pct"], lower_is_better=False)
                    + '</div>', unsafe_allow_html=True)

        if rep.get("typical_miss_gap") and rep.get("by_month"):
            gap = rep["typical_miss_gap"]
            _verdict = {"better": "That is a real difference: the whole margin of error is on the model's side.",
                        "worse": "That is a real difference, and it goes against the model.",
                        "no real difference": "That is inside the margin of error, so it counts as <b>no real difference</b>."}[rep["verdict"]]
            explain(f"<b>Month by month.</b> For each of the last {len(rep['by_month'])} months, the model was trained only on what came "
                    f"before that month, then tested on it. Its typical miss was {abs(gap['points']):.1f} points "
                    f"{'smaller' if gap['points'] < 0 else 'larger'} than the simple guess (margin of error: {gap['low']:+.1f} to {gap['high']:+.1f}). "
                    f"{_verdict} The model had the smaller typical miss in {rep['months_won']} of {len(rep['by_month'])} months.")
            bm = pd.DataFrame(rep["by_month"]).rename(columns={"simple_guess": "Simple guess", "model": "Model"})
            bm = bm.melt(id_vars=["month"], value_vars=["Simple guess", "Model"], var_name="Who", value_name="Typical miss (%)")
            st.altair_chart(
                alt.Chart(bm).mark_line(point=True).encode(
                    x=alt.X("month:N", title=None, axis=alt.Axis(labelAngle=-60)),
                    y=alt.Y("Typical miss (%):Q", title="Typical miss (%), lower is better"),
                    color=alt.Color("Who:N", title=None, scale=alt.Scale(domain=["Simple guess", "Model"], range=["#b9d1f0", "#e2b354"])),
                    tooltip=["month", "Who", "Typical miss (%)"]).properties(height=280),
                use_container_width=True)

        st.markdown("#### What it is built on")
        d = rep["data"]
        st.markdown(f'<div class="rise-items"><div class="rise-item"><div class="t">Data</div><div class="w">{d["daily_counts"]:,} daily page-view '
                    f'counts for {d["pages"]} teams and athletes, {d["first_day"]} to {d["last_day"]}, plus the dates of each team\'s games. '
                    f'No scores, no player statistics, no follower counts, no news.</div><div class="m">✅ Confirmed · '
                    f'<a href="https://wikimedia.org/api/rest_v1/" target="_blank">Wikimedia page-view API</a> · '
                    f'<a href="https://en.wikipedia.org/wiki/2026_WNBA_season" target="_blank">Wikipedia season pages</a></div></div>'
                    f'<div class="rise-item"><div class="t">Model</div><div class="w">{rep["chosen"]}, trained {rep["trained_on"]} and '
                    f're-scored {est["scored_on"].iloc[0]}. It looks at the last 28 days of each page (the level, the trend, how '
                    f'recent the last spike was) and at how many games the team has just played and has coming up.</div><div class="m">⚠️ ESTIMATE · Confidence {conf}</div></div>'
                    f'<div class="rise-item"><div class="t">What it cannot see</div><div class="w">Trades, injuries, big performances and news '
                    f'drive most spikes, and none of them are in the model. So single weeks can still be far off, which is why '
                    f'every estimate is shown as a range.</div><div class="m">Confidence will only be raised when the test results earn it.</div></div></div>',
                    unsafe_allow_html=True)
        export_button(est, "fan_estimates")
        st.caption("These are model estimates from public page-view counts. They are not facts, not forecasts of value, and not "
                   "financial, investment, or legal advice.")


if PAGE == "Fan interest":
    fi = view["fan_interest"]
    pv = fi[fi["metric"] == "wikipedia_pageviews"].copy() if not fi.empty else fi
    if pv.empty:
        st.info("No fan-interest data yet.")
    else:
        pv["date"] = pd.to_datetime(pv["date"])
        last = pv["date"].max()
        recent = pv[pv["date"] > last - pd.Timedelta(days=30)].groupby("entity")["value"].mean()
        prior = pv[(pv["date"] <= last - pd.Timedelta(days=30)) & (pv["date"] > last - pd.Timedelta(days=60))].groupby("entity")["value"].mean()
        team_ids = data["teams"].set_index("name")["id"]
        ath_team = data["athletes"].set_index("name")["team_id"]
        summ = pd.DataFrame({"views": recent, "prior": prior}).reset_index().rename(columns={"entity": "name"})
        summ["change"] = (summ["views"] / summ["prior"] - 1) * 100
        summ["kind"] = summ["name"].map(lambda n: "Team" if n in team_ids.index else "Athlete")
        explain("<b>What this measures:</b> the average number of times a day people opened each team's or athlete's "
                "<b>English Wikipedia page</b> over the last 30 days. It is free, public and counted the same way for everyone, "
                "so it is a fair signal of who has the public's attention right now. It is not TV viewers or social followers.")
        kind = st.radio("Show", ["Teams", "Athletes", "Both"], horizontal=True, key="fi_kind")
        sub = (summ if kind == "Both" else summ[summ["kind"] == kind[:-1]]).sort_values("views", ascending=False)
        if sub.empty:
            st.info("Nothing to show for this choice.")
        else:
            up = sub.dropna(subset=["change"]).sort_values("change", ascending=False)
            metric_row([("Most looked up", sub.iloc[0]["name"]),
                        ("Their views a day", f'{sub.iloc[0]["views"]:,.0f}'),
                        ("Rising fastest", None if up.empty else up.iloc[0]["name"], "Biggest increase against the 30 days before."),
                        ("Up by", None if up.empty else f'{up.iloc[0]["change"]:+.0f}%')])
            st.markdown("#### Wikipedia page views a day, last 30 days")
            show_all = len(sub) <= 15 or st.toggle(f"Show all {len(sub)}", key="fi_all")

            def _lab(r):
                mark = badge(team_ids[r["name"]], r["name"], 26) if r["name"] in team_ids.index else avatar(r["name"], ath_team.get(r["name"]), 26)
                return f'{mark}&nbsp; {r["name"]}'

            def _chg(r):
                if pd.isna(r["change"]):
                    return ""
                return f'<span class="{"rise-up" if r["change"] >= 0 else "rise-down"}">{"▲" if r["change"] >= 0 else "▼"} {abs(r["change"]):.0f}%</span>'

            with st.container(key="panel_fi_rank"):
                st.markdown(_bar_rows(sub if show_all else sub.head(15), "views", _lab, lambda r: f'{r["views"]:,.0f}', _chg), unsafe_allow_html=True)
            st.caption(f"Data through {last.date()}. The arrow compares the last 30 days with the 30 days before. Source: Wikimedia (official counts, people only, no bots).")
            st.markdown("#### How interest has moved")
            picks = st.multiselect("Compare", sub["name"].tolist(), default=sub["name"].head(5).tolist(), key="fi_picks")
            if picks:
                wk = (pv[pv["entity"].isin(picks)].set_index("date").groupby("entity")["value"].resample("W").mean().reset_index())
                st.altair_chart(alt.Chart(wk).mark_line(strokeWidth=2.5).encode(
                    x=alt.X("date:T", title=None), y=alt.Y("value:Q", title="Wikipedia page views a day (weekly average)"),
                    color=alt.Color("entity:N", title=None, legend=alt.Legend(orient="bottom", columns=3)),
                    tooltip=["entity", alt.Tooltip("date:T", title="Week ending"), alt.Tooltip("value:Q", format=",.0f", title="Views a day")],
                ).properties(height=340), width="stretch")
        export_button(summ.drop(columns="kind"), "fan_interest")


# ---------------------------------------------------------------- valuation gaps
if PAGE == "Valuation gaps":
    v = add_team_name(view["valuations"], teams_df)
    v = v[v["value_usd"].notna()] if not v.empty else v
    both = pd.DataFrame()
    if not v.empty:
        pvt = v.pivot_table(index=["team_id", "team", "year"], columns="outlet", values="value_usd", aggfunc="first")
        if {"Sportico", "Forbes"}.issubset(pvt.columns):
            both = pvt.dropna(subset=["Sportico", "Forbes"]).reset_index()
    if both.empty:
        st.info("No team has a value from both Sportico and Forbes for the same year yet.")
    else:
        both["gap"] = (both["Sportico"] - both["Forbes"]).abs()
        both["gap_pct"] = both["gap"] / both[["Sportico", "Forbes"]].min(axis=1)
        years = sorted(both["year"].unique(), reverse=True)
        yr = st.radio("Year", years, horizontal=True, key="vg_year", format_func=lambda y: str(int(y)))
        one = both[both["year"] == yr].sort_values("gap_pct", ascending=False)
        big = one.iloc[0]
        explain("Sportico and Forbes each publish what they think every team is worth, and they rarely match because each uses its own method. "
                f"For <b>{int(yr)}</b> the widest disagreement is over the <b>{big['team']}</b>: {_short_usd(big['gap'])} apart, "
                f"or {big['gap_pct']:.0%} of the lower figure. A wide gap means the market has not settled on a number, so treat any single figure with care.")
        metric_row([("Teams with two values", len(one)), ("Average gap", _short_usd(one["gap"].mean())),
                    ("Widest gap", _short_usd(one["gap"].max()), big["team"]),
                    ("Sportico is higher for", f'{int((one["Sportico"] > one["Forbes"]).sum())} of {len(one)}')])
        st.markdown(f"#### Each team's two values, {int(yr)}")
        top = float(max(one["Sportico"].max(), one["Forbes"].max())) or 1
        html = ('<div style="display:flex;gap:1.4rem;font-size:.8rem;color:#b9d1f0;margin-bottom:.4rem">'
                '<span><span class="rise-dot" style="background:#e2b354"></span> Sportico</span>'
                '<span><span class="rise-dot" style="background:#b9d1f0"></span> Forbes</span></div>')
        for _, r in one.iterrows():
            a_, b_ = r["Sportico"] / top * 100, r["Forbes"] / top * 100
            lo, hi = min(a_, b_), max(a_, b_)
            html += (f'<div class="rise-rank" style="grid-template-columns:15rem 1fr 11rem 5rem"><div class="l">{badge(r["team_id"], r["team"], 26)}&nbsp; {r["team"]}</div>'
                     f'<div class="track" style="background:#2b3750"><div class="fill" style="margin-left:{lo:.1f}%;width:{max(hi - lo, .6):.1f}%;background:#6a7ca3"></div>'
                     f'<span class="rise-dot abs" style="left:{a_:.1f}%;background:#e2b354"></span><span class="rise-dot abs" style="left:{b_:.1f}%;background:#b9d1f0"></span></div>'
                     f'<div class="v">{_short_usd(min(r["Sportico"], r["Forbes"]))} – {_short_usd(max(r["Sportico"], r["Forbes"]))}</div>'
                     f'<div class="x"><b style="color:#edca85">{r["gap_pct"]:.0%}</b></div></div>')
        with st.container(key="panel_vg"):
            st.markdown(html.replace("$", "&#36;"), unsafe_allow_html=True)
        st.caption("Each dot is one outlet's published value. The grey bar between them is the gap; the last column is the gap as a share of the lower value.")
        cnt = v.groupby(["team", "year"])["outlet"].nunique()
        only = cnt[cnt == 1].reset_index()
        if not only.empty:
            st.caption("Only one outlet has published a value for: "
                       + ", ".join(f"{r['team']} ({int(r['year'])})" for _, r in only.sort_values(["year", "team"]).iterrows()) + ".")
        export_button(both.drop(columns="team_id"), "valuation_gaps")


# ---------------------------------------------------------------- owner map (plain reading: owner -> team -> what else they hold)
def _holdings(text) -> list:
    """'League: Name; League: Name' -> [(league, name)]"""
    out = []
    for part in str(text or "").split(";"):
        part = part.strip()
        if not part:
            continue
        lg, _, nm = part.partition(":")
        out.append((lg.strip(), nm.strip()) if nm.strip() else ("", lg.strip()))
    return out


if PAGE == "Owner map":
    ow = add_team_name(view["owners"], teams_df)
    if ow.empty:
        st.info("No owners match the current filters.")
    else:
        ow = ow.assign(_h=ow["other_holdings"].map(lambda t: _holdings(t) if isinstance(t, str) else []))
        multi = ow[ow["_h"].map(len) > 0]
        leagues = pd.Series([lg for hs in ow["_h"] for lg, _ in hs if lg]).value_counts()
        explain("<b>How to read this:</b> each line is one owner. Read it left to right: <b>who they are</b>, the <b>team they own a stake in</b>, "
                "and <b>what else they own</b> in sport. It shows which teams are backed by people who also own men's teams or other properties.")
        metric_row([("Owners and investors", ow["owner_or_group"].nunique()), ("Teams", ow["team_id"].nunique()),
                    ("Also own something else in sport", multi["owner_or_group"].nunique() or None),
                    ("Most common other league", None if leagues.empty else leagues.index[0])])
        if not leagues.empty:
            st.markdown("#### What else these owners hold, by league")
            st.altair_chart(_hbar(leagues.head(10).rename_axis("league").reset_index(name="holdings"), "holdings", "league", "League"), width="stretch")
        f1, f2 = st.columns([2, 1.4])
        team_pick = f1.selectbox("Team", ["All teams"] + sorted(ow["team"].dropna().unique()), key="om_team")
        only_multi = f2.toggle("Only owners who own something else", key="om_multi")
        sub = ow if team_pick == "All teams" else ow[ow["team"] == team_pick]
        if only_multi:
            sub = sub[sub["_h"].map(len) > 0]
        if sub.empty:
            st.info("No owners match this choice.")
        else:
            html = ('<div class="rise-flow head"><div>Owner</div><div></div><div>Team</div><div></div><div>Also owns</div></div>')
            for _, o in sub.sort_values(["team", "owner_or_group"]).iterrows():
                role = " · ".join(str(x) for x in (o["role"], o["stake_note"]) if isinstance(x, str) and x.strip())
                other = "".join(f'<span class="rise-pill" style="text-transform:none">{nm}{" (" + lg + ")" if lg else ""}</span> ' for lg, nm in o["_h"])
                dashed = "" if o["label"] == "Confirmed" else " dash"
                html += (f'<div class="rise-flow"><div class="box"><a href="{o["source_url"]}" target="_blank">{o["owner_or_group"]}</a>'
                         f'<small>{role}</small></div><div class="arr{dashed}">owns a stake in</div>'
                         f'<div class="box team">{badge(o["team_id"], o["team"], 28)}&nbsp; {o["team"]}</div>'
                         + (f'<div class="arr">and also</div><div class="other">{other}</div>' if other else '<div></div><div class="other none">Nothing else on record</div>')
                         + '</div>')
            with st.container(key="panel_om"):
                st.markdown(html.replace("$", "&#36;"), unsafe_allow_html=True)
            st.caption("A dotted arrow means the ownership is Reported, not Confirmed. Click an owner's name for the source.")
        export_button(ow.drop(columns="_h"), "owners_and_holdings")


# ---------------------------------------------------------------- expansion
if PAGE == "Expansion":
    ex = view["expansion"]
    if ex.empty:
        st.info("No expansion cities match the current filters.")
    else:
        fees = ex["expansion_fee_usd"].dropna()
        explain("<b>Expansion</b> means the league adding new teams in new cities. This page tracks every city in that process: "
                "<b>Launched</b> (already playing), <b>Awarded</b> (the league has granted a team that has not started yet), "
                "<b>Bidding</b> (an ownership group has formally applied) and <b>Rumored</b> (named in reports only). "
                "It matters because each new team is a new set of sponsors, a new arena deal and a price tag that resets what teams are worth.")
        metric_row([("Cities tracked", ex["city"].nunique()),
                    ("Launched or awarded", int(ex["status"].isin(["awarded", "launched"]).sum()) or None),
                    ("Bidding or rumored", int(ex["status"].isin(["bidding", "rumored"]).sum()) or None),
                    ("Highest reported fee", None if fees.empty else _short_usd(fees.max()), "The largest expansion fee that has been published.")])
        timeline = ex.dropna(subset=["target_season"])
        if not timeline.empty:
            st.markdown("#### When each team is due to start")
            st.altair_chart(alt.Chart(timeline).mark_circle(size=260).encode(
                x=alt.X("target_season:O", title="First season"), y=alt.Y("city:N", title=None, sort=alt.EncodingSortField("target_season")),
                color=alt.Color("status:N", title=None, legend=alt.Legend(orient="bottom", labelExpr="upper(slice(datum.label, 0, 1)) + slice(datum.label, 1)"),
                                scale=alt.Scale(domain=list(EXPANSION_STATUSES), range=["#b9d1f0", "#c792ea", "#e2b354", "#7fe3a8", "#8c97ad"])),
                tooltip=["city", "league", "status", "team_name", "ownership_group", alt.Tooltip("expansion_fee_usd:Q", format="$,.0f", title="Fee")],
            ).properties(height=max(140, 42 * timeline["city"].nunique())), width="stretch")
        names_ = {"launched": "Launched: already playing", "awarded": "Awarded: team granted, not yet playing",
                  "bidding": "Bidding: formally applied", "rumored": "Rumored: named in reports", "withdrawn": "Withdrawn"}
        for status in ("launched", "awarded", "bidding", "rumored", "withdrawn"):
            grp = ex[ex["status"] == status].sort_values(["target_season", "city"])
            if grp.empty:
                continue
            st.markdown(f"#### {names_[status]} ({len(grp)})")
            cards = ""
            for _, r in grp.iterrows():
                facts = []
                if pd.notna(r["target_season"]):
                    facts.append(f'<span class="k">First season</span> <b>{int(r["target_season"])}</b>')
                if pd.notna(r["expansion_fee_usd"]):
                    facts.append(f'<span class="k">Fee</span> <b>{_short_usd(r["expansion_fee_usd"])}</b>')
                team = r["team_name"] if isinstance(r.get("team_name"), str) and r["team_name"] else ""
                group = r["ownership_group"] if isinstance(r.get("ownership_group"), str) and r["ownership_group"] else ""
                note = r["note"] if isinstance(r.get("note"), str) else ""
                note = (note[:170].rsplit(" ", 1)[0] + "…") if len(note) > 170 else note
                cards += (f'<div class="rise-item"><div class="t"><a href="{r["source_url"]}" target="_blank">{r["city"]}</a>'
                          + (f'<span class="sub">{team}</span>' if team else "") + "</div>"
                          + (f'<div class="w"><span style="color:#b9d1f0">Ownership group:</span> {group}</div>' if group else "")
                          + (f'<div class="f">{" &nbsp;·&nbsp; ".join(facts)}</div>' if facts else "")
                          + (f'<div class="w">{note}</div>' if note else "")
                          + f'<div class="m">{label_tier(r)} · <a href="{r["source_url"]}" target="_blank">source</a></div></div>')
            st.markdown(f'<div class="rise-items">{cards}</div>'.replace("$", "&#36;"), unsafe_allow_html=True)
        exp_news = view["news_items"][view["news_items"]["category"] == "expansion"] if not view["news_items"].empty else view["news_items"]
        if not exp_news.empty:
            st.markdown("#### Expansion in the news")
            news_cards(exp_news, "exp")
        export_button(ex, "expansion")


# ---------------------------------------------------------------- athlete value (estimate ranges, shown as charts)
if PAGE == "Athlete value":
    explain("<b>What this is:</b> an estimate of how much each athlete could earn from brands in a year (endorsements and sponsorships). "
            "It is <b>not</b> salary and not net worth. RISE never gives one number. Each method produces its own range from public information; "
            "the <b>gold bar</b> is where the methods agree (most likely), and the <b>pale bar</b> is the widest range across all of them. Not financial advice.")
    try:
        base = load_assumptions()
    except Exception as e:  # noqa: BLE001
        st.error(f"Could not read {ASSUMPTIONS_PATH.name}: {e}")
        base = None
    if base is not None:
        with st.expander("Admin: the multipliers behind the estimate"):
            assumptions: dict[str, Assumption] = {}
            for key, a in base.items():
                c1, c2, c3 = st.columns([2, 1, 1])
                c1.markdown(f"**{cap(key.replace('usd_per_', 'dollars per ').replace('_', ' '))}** · {a.unit}" + (" · switched off" if a.high == 0 else ""))
                lo = c2.number_input("low", value=float(a.low), min_value=0.0, key=f"lo_{key}", format="%.4f")
                hi = c3.number_input("high", value=float(a.high), min_value=0.0, key=f"hi_{key}", format="%.4f")
                changed = (lo != a.low) or (hi != a.high)
                assumptions[key] = Assumption(key, lo, max(lo, hi), a.unit, a.is_placeholder and not changed, a.note)
                if a.note:
                    st.caption(a.note)
        with sqlite3.connect(DB_PATH) as conn:
            inputs = pd.read_sql_query("SELECT * FROM athlete_value_inputs", conn)
        inputs = inputs[inputs["athlete_id"].isin(view["athletes"]["id"])]
        if inputs.empty:
            st.info("No athletes match the current filters.")
        else:
            est = estimate_table(inputs, assumptions)
            have = est.dropna(subset=["wide_low"]).sort_values("core_high", ascending=False)
            none = est[est["wide_low"].isna()]
            _team_of = data["athletes"].set_index("id")["team_id"]
            metric_row([("Athletes with an estimate", len(have)),
                        ("Highest most-likely range", None if have.empty else _range_text(have.iloc[0]["core_low"], have.iloc[0]["core_high"]),
                         None if have.empty else have.iloc[0]["athlete"]),
                        ("Middle athlete", None if have.empty else _range_text(have["core_low"].median(), have["core_high"].median()),
                         "The median of the most-likely ranges."),
                        ("Using 2 or more methods", int((have["methods_used"] >= 2).sum()) or None,
                         "Estimates backed by more than one kind of public information are more reliable.")])
            if have.empty:
                st.info("No athlete has enough public information for an estimate yet.")
            else:
                st.markdown("#### Estimated endorsement value a year")
                scale = st.radio("Scale", ["Fit everyone", "Zoom in on the pack"], horizontal=True, key="av_scale",
                                 help="A few stars are far above the rest. Zooming in makes the others readable; bars that run off the edge are cut short.")
                top = float(have["wide_high"].max()) if scale == "Fit everyone" else float(have["core_high"].quantile(.75) * 2 or have["wide_high"].max())
                show_all = len(have) <= 15 or st.toggle(f"Show all {len(have)}", key="av_all")
                html = ('<div style="display:flex;gap:1.4rem;font-size:.8rem;color:#b9d1f0;margin-bottom:.4rem">'
                        '<span><span class="rise-dot" style="background:#e2b354;border-radius:3px"></span> Most likely</span>'
                        '<span><span class="rise-dot" style="background:#6a7ca3;border-radius:3px"></span> Widest range</span></div>')
                for _, r in (have if show_all else have.head(15)).iterrows():
                    wl, wh = min(r["wide_low"] / top * 100, 100), min(r["wide_high"] / top * 100, 100)
                    cl, ch = min(r["core_low"] / top * 100, 100), min(r["core_high"] / top * 100, 100)
                    html += (f'<div class="rise-rank" style="grid-template-columns:15rem 1fr 10rem 6.5rem"><div class="l">'
                             f'{avatar(r["athlete"], _team_of.get(r["athlete_id"]), 26)}&nbsp; {r["athlete"]}</div>'
                             f'<div class="track"><div class="fill" style="position:absolute;left:{wl:.1f}%;width:{max(wh - wl, .8):.1f}%;background:#6a7ca3"></div>'
                             f'<div class="fill" style="position:absolute;left:{cl:.1f}%;width:{max(ch - cl, .8):.1f}%"></div></div>'
                             f'<div class="v" style="color:#edca85">{_range_text(r["core_low"], r["core_high"])}</div>'
                             f'<div class="x" style="color:#b9d1f0">{_count(r["methods_used"], "method")}</div></div>')
                with st.container(key="panel_av"):
                    st.markdown(html.replace("$", "&#36;"), unsafe_allow_html=True)
                st.caption("The number on the right is the most-likely range. More methods means more kinds of public information behind it.")

                st.markdown("#### Look inside one estimate")
                who = st.selectbox("Athlete", have["athlete"].tolist(), key="av_who", label_visibility="collapsed")
                r = have[have["athlete"] == who].iloc[0]
                c1, c2 = st.columns([1.5, 1], gap="large")
                with c1:
                    st.markdown(range_bars([(METHOD_NAMES[m][0], r[f"{m}_low"], r[f"{m}_high"], METHOD_NAMES[m][1])
                                            for m in ("cited_media", "deals", "social", "attention")]), unsafe_allow_html=True)
                with c2:
                    st.markdown('<div class="rise-items" style="grid-template-columns:1fr 1fr">' + "".join(
                        f'<div class="rise-item"><div class="f"><span class="k">{k_}</span><br><b style="font-size:1.15rem">{v_}</b></div></div>'
                        for k_, v_ in (("Followers", None if pd.isna(r["social_followers"]) else f'{r["social_followers"]:,.0f}'),
                                       ("Brand deals", int(r["deal_count"]) or None),
                                       ("Published deal prices", None if pd.isna(r["disclosed_deal_total_usd"]) else _short_usd(r["disclosed_deal_total_usd"])),
                                       ("Media earnings figures", int(r["cited_value_count"]) or None),
                                       ("Wikipedia views a day", None if pd.isna(r["avg_daily_pageviews"]) else f'{r["avg_daily_pageviews"]:,.0f}'))
                        if v_ is not None).replace("$", "&#36;") + "</div>", unsafe_allow_html=True)
                    st.caption("The public facts this estimate is built from.")

                st.markdown(f"#### How {who}'s estimate has changed")
                arow = view["athletes"][view["athletes"]["name"] == who].iloc[0].to_dict()
                trend = estimate_trend(arow, data["athlete_deals"], data["athlete_cited_values"], data["fan_interest"], assumptions)
                if len(trend) < 2:
                    explain("There is no history to draw yet. A trend needs facts dated in at least two different months, and every fact on record "
                            f"for {who} carries a single date. The line will appear as new deals, follower counts and earnings reports are added over time.")
                else:
                    tb = alt.Chart(trend).encode(x=alt.X("date:T", title=None))
                    st.altair_chart((tb.mark_area(color="#6a7ca3", opacity=.9, interpolate="step-after").encode(
                        y=alt.Y("wide_low:Q", title="Estimated value a year", axis=alt.Axis(format="$~s")), y2="wide_high:Q")
                        + tb.mark_area(color="#e2b354", opacity=.9, interpolate="step-after").encode(y="core_low:Q", y2="core_high:Q")
                        ).properties(height=280), width="stretch")
                    st.caption("Gold = most likely, pale = widest range. A jump means a new fact (a deal, an earnings report) was dated that month.")
            if not none.empty:
                st.markdown("#### Not enough public information yet")
                st.markdown(" ".join(f'<span class="rise-pill" style="text-transform:none">{n}</span>' for n in sorted(none["athlete"])), unsafe_allow_html=True)
                st.caption("These athletes have no follower count, brand deal or media earnings figure on record, so RISE shows no estimate instead of guessing.")
            with st.expander("How each method works"):
                st.markdown(
                    "- **What media have reported:** the lowest to highest off-court earnings figure published for the most recent year. No multipliers.\n"
                    "- **Deals on record:** published deal prices, plus a typical low and high amount for each deal whose price was not published.\n"
                    "- **Social following:** followers multiplied by a typical low and high yearly earning per follower.\n"
                    "- **Most likely range:** the middle of the methods. **Widest range:** the lowest low to the highest high.\n"
                    "- A method is skipped when its facts are missing. Nothing is filled in.")
            export_button(est, "athlete_value")


# ---------------------------------------------------------------- deals by industry
if PAGE == "Industries":
    allx = combined_deals(view["deals"], view["athlete_deals"], data["teams"], data["athletes"])
    if allx.empty:
        st.info("No deals match the current filters.")
    else:
        explain("<b>What this shows:</b> which kinds of companies are putting money into women's basketball. These are <b>brand and sponsorship deals</b> "
                "(a company paying to be associated with a league, a team or an athlete), not investments in teams. "
                "<b>Spending</b> counts only deals whose price was published, so it is a floor, not the full picture.")
        kinds = st.radio("Include", ["All deals", "Team and league deals", "Athlete deals"], horizontal=True, key="ind_kinds")
        if kinds == "Team and league deals":
            allx = allx[allx["deal_kind"] == "team / league deal"]
        elif kinds == "Athlete deals":
            allx = allx[allx["deal_kind"] == "athlete deal"]
        g = allx.groupby("industry")
        by_ind = pd.DataFrame({"deals": g.size(), "brands": g["partner"].nunique(), "priced": g["value_usd"].count(),
                               "spend": g["value_usd"].sum(min_count=1)}).reset_index().sort_values("deals", ascending=False)
        top = by_ind.iloc[0]
        sp = by_ind.dropna(subset=["spend"]).sort_values("spend", ascending=False)
        metric_row([("Industries", len(by_ind)), ("Most active", cap(top["industry"]), f'{int(top["deals"])} deals'),
                    ("Deals with a published price", int(by_ind["priced"].sum()) or None),
                    ("Biggest published spend", None if sp.empty else cap(sp.iloc[0]["industry"]), None if sp.empty else _short_usd(sp.iloc[0]["spend"]))])
        c1, c2 = st.columns(2, gap="large")
        with c1:
            st.markdown("#### Number of deals")
            st.altair_chart(_hbar(by_ind, "deals", "industry", "Industry"), width="stretch")
        with c2:
            st.markdown("#### Published spending")
            if sp.empty:
                st.caption("No deal in this view has a published price.")
            else:
                st.altair_chart(_hbar(sp, "spend", "industry", "Industry", LIME, money=True), width="stretch")
                missing = [cap(i) for i in by_ind[by_ind["spend"].isna()]["industry"]]
                if missing:
                    st.caption("No published prices yet for: " + ", ".join(missing) + ". Brands in these industries have deals on record but did not disclose what they paid.")
        st.markdown("#### Inside each industry")
        pick = st.radio("Industry", by_ind["industry"].tolist(), horizontal=True, key="ind_pick", format_func=cap, label_visibility="collapsed")
        one = allx[allx["industry"] == pick]
        brands = one.groupby("partner").agg(deals=("partner", "size"), spend=("value_usd", lambda s_: s_.sum(min_count=1)),
                                            who=("counterparty", lambda s_: ", ".join(list(dict.fromkeys(s_))[:4]) + (f" +{s_.nunique() - 4} more" if s_.nunique() > 4 else "")),
                                            src=("source_url", "first")).reset_index().sort_values(["deals", "partner"], ascending=[False, True])
        explain(f"<b>{cap(pick)}</b>: {_count(len(one), 'deal')} from {_count(len(brands), 'brand')}"
                + (f", with {_short_usd(one['value_usd'].sum())} in published prices" if one["value_usd"].notna().any() else "") + ".")
        cards = ""
        for _, b in brands.iterrows():
            cards += (f'<div class="rise-item"><div class="t" style="display:flex;gap:.6rem;align-items:center">{brand_logo(b["partner"], 30)}'
                      f'<a href="{b["src"]}" target="_blank">{b["partner"]}</a></div>'
                      f'<div class="f"><span class="k">Deals</span> <b>{int(b["deals"])}</b>'
                      + (f' &nbsp;·&nbsp; <span class="k">Published</span> <b>{_short_usd(b["spend"])}</b>' if pd.notna(b["spend"]) else "")
                      + f'</div><div class="w">With {b["who"]}</div></div>')
        st.markdown(f'<div class="rise-items">{cards}</div>'.replace("$", "&#36;"), unsafe_allow_html=True)
        st.markdown("#### Which teams each industry is around")
        tm = allx.assign(team=allx["counterparty"])
        if kinds != "Athlete deals":
            tm = tm[tm["deal_kind"] == "team / league deal"]
        heat = tm.groupby(["team", "industry"]).size().reset_index(name="deals")
        if heat.empty or kinds == "Athlete deals":
            st.caption("Switch to team and league deals to see this.")
        else:
            st.altair_chart(alt.Chart(heat).mark_rect(cornerRadius=3).encode(
                x=alt.X("industry:N", title=None, axis=alt.Axis(labelAngle=-30, orient="top", labelExpr="upper(slice(datum.label, 0, 1)) + slice(datum.label, 1)")),
                y=alt.Y("team:N", title=None, axis=alt.Axis(labelLimit=240)),
                color=alt.Color("deals:Q", title="Deals", scale=alt.Scale(range=["#6a7ca3", "#e2b354"]), legend=alt.Legend(tickMinStep=1)),
                tooltip=["team", "industry", "deals"]).properties(height=max(160, 28 * heat["team"].nunique()) + 60), width="stretch")
        export_button(allx, "deals_by_industry")


# ---------------------------------------------------------------- brand fit (score bars)
def _score_rows(df: pd.DataFrame, top: float, mark, parts: list) -> str:
    """One row per candidate: picture, name, a bar from 0 to the top score, the score, and what earned it."""
    out = ""
    for _, r in df.iterrows():
        tags = " ".join(f'<span class="rise-pill" style="text-transform:none">{lab}</span>' for col, lab in parts if r.get(col, 0))
        out += (f'<div class="rise-rank" style="grid-template-columns:16rem 1fr 4.5rem;row-gap:.2rem"><div class="l">{mark(r)}&nbsp; {r["name"]}</div>'
                f'<div class="track"><div class="fill" style="width:{max(r["score"] / top * 100, 1):.1f}%"></div></div>'
                f'<div class="v" style="color:#edca85">{r["score"]:.0f}<span style="color:#b9d1f0;font-weight:500;font-size:.75rem"> / 100</span></div>'
                f'<div style="grid-column:2 / 4;line-height:1.9">{tags}</div></div>')
    return out


if PAGE == "Brand fit":
    explain("<b>What this does:</b> tell it a brand's industry, a city and a goal, and it ranks the athletes, teams and events already in RISE by how well they fit. "
            "Each one gets a <b>fit score from 0 to 100</b>. The tags under each bar show what earned the points. It ranks who to look at first; it is not a valuation.")
    bf_cities = set()
    for n in ("teams", "athlete_city_ties", "events"):
        if not data[n].empty:
            bf_cities |= set(data[n]["city"].dropna().str.strip())
    _cov = set(data["local_partners"]["city"].dropna()) if not data["local_partners"].empty else set()
    b1, b2, b3 = st.columns(3)
    bf_ind = b1.selectbox("Brand industry", INDUSTRIES, key="bf_ind", format_func=cap)
    bf_city = b2.selectbox("City", ["(any)"] + sorted(c for c in bf_cities if c in _cov) + sorted(c for c in bf_cities if c not in _cov), key="bf_city")
    bf_goal = b3.selectbox("Goal", GOALS, key="bf_goal", format_func=cap)
    city_arg = None if bf_city == "(any)" else bf_city
    w = GOAL_WEIGHTS[bf_goal]
    max_pts = 3 * w["city"] + 2 * w["industry"] + 2 * w["reach"]
    ra = rank_athletes(bf_ind, city_arg, bf_goal, view["athletes"], view["athlete_city_ties"], view["athlete_deals"], data["teams"])
    rt = rank_teams(bf_ind, city_arg, bf_goal, view["teams"], view["deals"], data["fan_interest"])
    re_ = rank_events(city_arg, bf_goal, view["events"])
    _aid = data["athletes"].set_index("name")["team_id"]
    _tid = data["teams"].set_index("name")["id"]
    parts = [("city_pts", f"Tied to {bf_city}" if city_arg else "City tie"), ("industry_pts", f"Has {bf_ind} deals already"), ("reach_pts", "Large audience")]
    t_a, t_t, t_e = st.tabs([f"Athletes ({len(ra)})", f"Teams ({len(rt)})", f"Events ({len(re_)})"])
    with t_a:
        if ra.empty:
            st.info("No athletes on record.")
        else:
            ra = ra.assign(score=ra["score"] / max_pts * 100)
            ra = ra[ra["score"] > 0] if (ra["score"] > 0).any() else ra
            show_all = len(ra) <= 12 or st.toggle(f"Show all {len(ra)}", key="bf_all_a")
            with st.container(key="panel_bf_a"):
                st.markdown(_score_rows(ra if show_all else ra.head(12), 100, lambda r: avatar(r["name"], _aid.get(r["name"]), 30), parts), unsafe_allow_html=True)
            st.caption("An athlete who already has deals in this industry clearly fits it, but the category may be taken, so check exclusivity.")
    with t_t:
        if rt.empty:
            st.info("No teams on record.")
        else:
            rt = rt.assign(score=rt["score"] / max_pts * 100)
            with st.container(key="panel_bf_t"):
                st.markdown(_score_rows(rt, 100, lambda r: badge(_tid.get(r["name"]), r["name"], 30), parts), unsafe_allow_html=True)
    with t_e:
        if re_.empty:
            st.info("No events on record for this choice.")
        else:
            re_ = re_.assign(score=re_["score"] / 6 * 100)
            eparts = [("city_pts", f"In {bf_city}" if city_arg else "In the city"), ("goal_fit_pts", f"Suits the {bf_goal} goal"), ("upcoming_pts", "Still to come")]
            show_all = len(re_) <= 12 or st.toggle(f"Show all {len(re_)}", key="bf_all_e")
            sub = re_ if show_all else re_.head(12)
            with st.container(key="panel_bf_e"):
                st.markdown(_score_rows(sub.assign(name=sub["name"] + sub["date"].map(lambda d: f" ({d})" if isinstance(d, str) else "")), 100,
                                        lambda r: "", eparts), unsafe_allow_html=True)
    with st.expander("How the score is worked out"):
        st.markdown(
            f"For the **{bf_goal}** goal the score weighs three things: a tie to the city (×{w['city']:g}), deals already in the brand's industry (×{w['industry']:g}) "
            f"and audience size (×{w['reach']:g}). The total is scaled so the best possible fit is 100.\n\n"
            "- **City tie:** hometown or current team counts most, then college, then a past team. A team scores if it is based in the city.\n"
            "- **Industry:** one point per deal on record in the brand's industry, up to two.\n"
            "- **Audience:** athletes by social followers, teams by daily Wikipedia views, ranked into thirds.\n"
            "- **Events** score on being in the city, suiting the goal, and still being ahead.")


# ---------------------------------------------------------------- one-page reports
if PAGE == "Reports":
    st.caption("One-page briefs built only from rows in RISE, each with its label and source. "
               "Missing items say 'not disclosed' or 'not on record'.")
    kind = st.radio("Brief for a", ["Team", "Athlete", "City"], horizontal=True, key="rep_kind")
    report = None
    if kind == "Team":
        if view["teams"].empty:
            st.info("No teams match the current filters.")
        else:
            tname = st.selectbox("Team", view["teams"]["name"].tolist(), key="rep_team")
            report = reports.team_report(view["teams"][view["teams"]["name"] == tname].iloc[0]["id"], view)
    elif kind == "Athlete":
        if view["athletes"].empty:
            st.info("No athletes match the current filters.")
        else:
            aname = st.selectbox("Athlete", view["athletes"]["name"].tolist(), key="rep_ath")
            try:
                rep_assump = load_assumptions()
            except Exception:  # noqa: BLE001
                rep_assump = None
            with sqlite3.connect(DB_PATH) as conn:
                rep_inputs = pd.read_sql_query("SELECT * FROM athlete_value_inputs", conn)
            report = reports.athlete_report(view["athletes"][view["athletes"]["name"] == aname].iloc[0]["id"],
                                            view, rep_assump, rep_inputs)
    else:
        rep_cities = set()
        for n in ("teams", "expansion", "events", "local_partners", "athlete_city_ties"):
            if not view[n].empty:
                rep_cities |= set(view[n]["city"].dropna().str.strip())
        if not rep_cities:
            st.info("No cities on record.")
        else:
            report = reports.city_report(st.selectbox("City", sorted(rep_cities), key="rep_city"), view)

    if report is not None:
        md = reports.to_markdown(report)
        slug_ = "".join(ch if ch.isalnum() else "-" for ch in report.title.lower()).strip("-")
        r1, r2 = st.columns(2)
        r1.download_button("Download brief (Markdown)", md, file_name=f"rise-{slug_}.md", mime="text/markdown",
                           width="stretch", key="rep_md")
        try:
            r2.download_button("Download brief (one-page PDF)", reports.to_pdf(report), file_name=f"rise-{slug_}.pdf",
                               mime="application/pdf", width="stretch", key="rep_pdf")
        except ValueError as err:
            r2.warning(str(err))
        st.markdown("#### On-screen dashboard")
        if kind == "Team":
            _tid_ = view["teams"][view["teams"]["name"] == tname].iloc[0]["id"]
            _tv = view["valuations"][view["valuations"]["team_id"] == _tid_].dropna(subset=["value_usd"])
            _ta = view["athletes"][view["athletes"]["team_id"] == _tid_]
            _tad = view["athlete_deals"][view["athlete_deals"]["athlete_id"].isin(_ta["id"])]
            _v30, _vch = _views_30d(tname)
            _lat = _tv[_tv["year"] == _tv["year"].max()] if not _tv.empty else _tv
            st.markdown(f'<div class="rise-head" style="display:flex;gap:1rem;align-items:center">{badge(_tid_, tname, 56)}<div class="name">{tname}</div></div>', unsafe_allow_html=True)
            metric_row([("Published value", None if _lat.empty else _value_text(_lat["value_usd"].min(), _lat["value_usd"].max())),
                        ("Owners", len(view["owners"][view["owners"]["team_id"] == _tid_]) or None),
                        ("Athletes on record", len(_ta) or None), ("Athlete brand deals", len(_tad) or None),
                        ("Wikipedia views a day", None if _v30 is None else f"{_v30:,.0f}")])
            d1, d2 = st.columns(2, gap="large")
            with d1:
                st.markdown("#### Published value by year")
                if _tv.empty:
                    st.caption("No published valuations.")
                else:
                    st.altair_chart(alt.Chart(_tv).mark_line(point=alt.OverlayMarkDef(size=80), strokeWidth=3).encode(
                        x=alt.X("year:O", title=None), y=alt.Y("value_usd:Q", title=None, axis=alt.Axis(format="$~s")),
                        color=alt.Color("outlet:N", title=None, scale=alt.Scale(range=[VIOLET, LIME]), legend=alt.Legend(orient="bottom"))).properties(height=240), width="stretch")
            with d2:
                st.markdown("#### Fan interest")
                _ch = views_chart(tname, 240)
                st.altair_chart(_ch, width="stretch") if _ch is not None else st.caption("No fan-interest data.")
            if not _tad.empty:
                st.markdown("#### Industries around this team's athletes")
                st.altair_chart(_hbar(_tad.groupby("industry").size().reset_index(name="deals"), "deals", "industry", "Industry"), width="stretch")
        elif kind == "Athlete":
            _a = view["athletes"][view["athletes"]["name"] == aname].iloc[0]
            _ad_ = view["athlete_deals"][view["athlete_deals"]["athlete_id"] == _a["id"]]
            _v30, _vch = _views_30d(aname)
            _e = rep_inputs[rep_inputs["athlete_id"] == _a["id"]]
            _est_ = estimate_table(_e, rep_assump).iloc[0] if rep_assump is not None and not _e.empty else None
            st.markdown(f'<div class="rise-head" style="display:flex;gap:1rem;align-items:center">{avatar(aname, _a["team_id"], 56)}<div class="name">{aname}</div></div>', unsafe_allow_html=True)
            metric_row([("Followers", None if _est_ is None or pd.isna(_est_["social_followers"]) else f'{_est_["social_followers"]:,.0f}'),
                        ("Brand deals", len(_ad_) or None),
                        ("Endorsement value a year (ESTIMATE)", None if _est_ is None or not _est_["methods_used"] else _range_text(_est_["core_low"], _est_["core_high"])),
                        ("Wikipedia views a day", None if _v30 is None else f"{_v30:,.0f}")])
            d1, d2 = st.columns(2, gap="large")
            with d1:
                st.markdown("#### Deals by industry")
                if _ad_.empty:
                    st.caption("No brand deals on record.")
                else:
                    st.altair_chart(_hbar(_ad_.groupby("industry").size().reset_index(name="deals"), "deals", "industry", "Industry"), width="stretch")
            with d2:
                st.markdown("#### Fan interest")
                _ch = views_chart(aname, 240)
                st.altair_chart(_ch, width="stretch") if _ch is not None else st.caption("No fan-interest data.")
            if _est_ is not None and _est_["methods_used"]:
                st.markdown("#### How the estimate is built")
                st.markdown(range_bars([(METHOD_NAMES[m][0], _est_[f"{m}_low"], _est_[f"{m}_high"], METHOD_NAMES[m][1])
                                        for m in ("cited_media", "deals", "social", "attention")]), unsafe_allow_html=True)
        else:
            _city = report.title.split(":")[-1].strip() if ":" in report.title else st.session_state.get("rep_city", "")
            _city = st.session_state.get("rep_city", _city)
            _lp = view["local_partners"][view["local_partners"]["city"] == _city] if not view["local_partners"].empty else view["local_partners"]
            _ev = view["events"][view["events"]["city"] == _city] if not view["events"].empty else view["events"]
            _ti = view["athlete_city_ties"][view["athlete_city_ties"]["city"] == _city] if not view["athlete_city_ties"].empty else view["athlete_city_ties"]
            _tm = view["teams"][view["teams"]["city"] == _city]
            st.markdown(f'<div class="rise-head"><div class="name">{_city}</div></div>', unsafe_allow_html=True)
            metric_row([("Teams", len(_tm) or None), ("Athletes with a tie", _ti["athlete_id"].nunique() or None),
                        ("Local partners", len(_lp) or None), ("Events", len(_ev) or None)])
            d1, d2 = st.columns(2, gap="large")
            with d1:
                st.markdown("#### Local partners by type")
                if _lp.empty:
                    st.caption("No local partners on record.")
                else:
                    st.altair_chart(_hbar(_lp.groupby("type").size().reset_index(name="partners"), "partners", "type", "Type"), width="stretch")
            with d2:
                st.markdown("#### Athlete ties by kind")
                if _ti.empty:
                    st.caption("No athlete ties on record.")
                else:
                    st.altair_chart(_hbar(_ti.groupby("tie_type").size().reset_index(name="athletes"), "athletes", "tie_type", "Tie", LIME), width="stretch")
        with st.expander("Full text of the brief"):
            st.markdown(md.replace("$", "\\$"))




# ---------------------------------------------------------------- team profile
if PAGE == "Team profile":
    tv = view["teams"]
    if tv.empty:
        st.info("No teams match the current filters.")
    else:
        _opts = tv["name"].tolist()
        _target = st.session_state.pop("_team_target", None)
        if _target in _opts:
            st.session_state["profile_team"] = _target
        name = st.selectbox("Team", _opts, key="profile_team", label_visibility="collapsed")
        t = tv[tv["name"] == name].iloc[0]
        tid = t["id"]
        _profile_head(name, t["league"], t["city"], t["status"],
                      None if pd.isna(t["start_year"]) else f"since {int(t['start_year'])}",
                      label_tier(t), mark=badge(tid, name, 72))
        st.markdown(f"<span style='font-size:.8rem'>[Source]({t['source_url']})"
                    + (f" · [Official site]({t['official_site']})" if t["official_site"] else "") + "</span>",
                    unsafe_allow_html=True)
        t_owners = view["owners"][view["owners"]["team_id"] == tid]
        t_deals = view["deals"][view["deals"]["team_id"] == tid]
        t_vals = view["valuations"][view["valuations"]["team_id"] == tid]
        t_vals = t_vals.dropna(subset=["value_usd"]) if not t_vals.empty else t_vals
        t_arena = view["arenas"][view["arenas"]["team_id"] == tid]
        t_ath = view["athletes"][view["athletes"]["team_id"] == tid]
        t_adeals = view["athlete_deals"][view["athlete_deals"]["athlete_id"].isin(t_ath["id"])] if not view["athlete_deals"].empty else view["athlete_deals"]
        _latest = t_vals[t_vals["year"] == t_vals["year"].max()] if not t_vals.empty else t_vals
        _v30, _vch = _views_30d(name)
        _dv = t_deals["value_usd"].dropna()
        metric_row([
            (f"Published value, {int(_latest['year'].max())}" if not _latest.empty else "Published value",
             None if _latest.empty else _value_text(_latest["value_usd"].min(), _latest["value_usd"].max()),
             "As published by Sportico and Forbes. A range when they differ. Not RISE's own view."),
            ("Owners and investors", len(t_owners) or None),
            ("Team deals", len(t_deals) or None),
            ("Reported deal value", None if _dv.empty else _short_usd(_dv.sum())),
            ("Athlete deals", len(t_adeals) or None, "Brand deals held by this team's athletes on record."),
            ("Wikipedia views a day", None if _v30 is None else f"{_v30:,.0f}", "Average daily views of the team's Wikipedia page, last 30 days."),
        ])
        pt_ = st.tabs(["Deals", "Ownership", "Valuations", "Athletes", "Arena", "Fan interest", "News"])
        with pt_[0]:
            if t_deals.empty and t_adeals.empty:
                st.info("No deals on record for this team or its athletes yet.")
            else:
                brands = sorted(set(t_deals["partner"]))
                explain((f"<b>{name}</b> has {_count(len(t_deals), 'team deal')} on record"
                         + (f" ({', '.join(brands[:4])})" if brands else "") + ". "
                         if len(t_deals) else f"No team-level deals are on record for <b>{name}</b> yet. ")
                        + (f"Its athletes hold {_count(len(t_adeals), 'brand deal')} between them, which shows which industries already "
                           "spend around this team." if len(t_adeals) else ""))
                if not t_adeals.empty:
                    c1, c2 = st.columns(2, gap="large")
                    with c1:
                        st.markdown("#### Where the athletes' deals are")
                        st.altair_chart(_hbar(t_adeals.groupby("industry").size().reset_index(name="deals"), "deals", "industry", "Industry"), width="stretch")
                    with c2:
                        st.markdown("#### Athletes with the most deals")
                        _an = t_ath.set_index("id")["name"]
                        _pa = t_adeals.assign(athlete=t_adeals["athlete_id"].map(_an)).groupby("athlete").size().reset_index(name="deals")
                        st.altair_chart(_hbar(_pa, "deals", "athlete", "Athlete", LIME), width="stretch")
                if not t_deals.empty:
                    st.markdown("#### Team deals")
                    deal_cards(t_deals.rename(columns={"partner": "brand"}), "brand", key="tp")
        with pt_[1]:
            if t_owners.empty:
                st.info("No owners on record for this team yet.")
            else:
                explain(f"{_count(len(t_owners), 'owner or investor')} on record for <b>{name}</b>. "
                        "Stakes are shown only where they have been made public.")
                cards = ""
                for _, o in t_owners.iterrows():
                    bits = " · ".join(str(x) for x in (o["role"], o["stake_note"]) if isinstance(x, str) and x.strip())
                    other = (f'<div class="w"><span style="color:#b9d1f0">Also holds:</span> {o["other_holdings"]}</div>'
                             if isinstance(o["other_holdings"], str) and o["other_holdings"].strip() else "")
                    cards += (f'<div class="rise-item"><div class="t"><a href="{o["source_url"]}" target="_blank">{o["owner_or_group"]}</a>'
                              f'<span class="sub">{bits}</span></div>{other}'
                              f'<div class="m">{label_tier(o)} · <a href="{o["source_url"]}" target="_blank">source</a></div></div>')
                st.markdown(f'<div class="rise-items">{cards}</div>'.replace("$", "&#36;"), unsafe_allow_html=True)
        with pt_[2]:
            if t_vals.empty:
                st.info("No published valuations for this team yet.")
            else:
                _first = t_vals.sort_values("year").groupby("outlet").agg(y0=("year", "first"), v0=("value_usd", "first"),
                                                                           y1=("year", "last"), v1=("value_usd", "last"))
                parts = []
                for outlet, r in _first.iterrows():
                    grow = f", up {r['v1'] / r['v0'] - 1:.0%} from {int(r['y0'])}" if r["y1"] > r["y0"] and r["v0"] else ""
                    parts.append(f"<b>{outlet}</b> put the team at <b>{_short_usd(r['v1'])}</b> in {int(r['y1'])}{grow}")
                gap = _latest["value_usd"].max() - _latest["value_usd"].min() if len(_latest) > 1 else 0
                explain("; ".join(parts) + ". " + (f"The two outlets are {_short_usd(gap)} apart for {int(_latest['year'].max())}, which is normal: "
                        "each uses its own method. " if gap else "") + "These are published estimates, not sale prices.")
                st.altair_chart(alt.Chart(t_vals).mark_line(point=alt.OverlayMarkDef(size=90), strokeWidth=3).encode(
                    x=alt.X("year:O", title=None), y=alt.Y("value_usd:Q", title=None, axis=alt.Axis(format="$~s")),
                    color=alt.Color("outlet:N", title=None, scale=alt.Scale(range=[VIOLET, LIME]), legend=alt.Legend(orient="bottom")),
                    tooltip=["outlet", "year", alt.Tooltip("value_usd:Q", format="$,.0f", title="Published value")]).properties(height=300), width="stretch")
                st.markdown('<div class="rise-items">' + "".join(
                    f'<div class="rise-item"><div class="t"><a href="{v["source_url"]}" target="_blank">{v["outlet"]}, {int(v["year"])}</a></div>'
                    f'<div class="f"><b style="font-size:1.3rem">{_short_usd(v["value_usd"])}</b></div>'
                    f'<div class="m">{label_tier(v)} · <a href="{v["source_url"]}" target="_blank">source</a></div></div>'
                    for _, v in t_vals.sort_values(["year", "outlet"], ascending=[False, True]).iterrows()).replace("$", "&#36;") + "</div>",
                    unsafe_allow_html=True)
        with pt_[3]:
            if t_ath.empty:
                st.info("No athletes on record for this team yet.")
            else:
                _nd = t_adeals.groupby("athlete_id").size() if not t_adeals.empty else pd.Series(dtype=int)
                explain(f"{_count(len(t_ath), 'athlete')} on record for <b>{name}</b>. Open a profile for deals, city ties and an estimated value range.")
                rows = list(t_ath.sort_values("social_followers", ascending=False, na_position="last").iterrows())
                for i in range(0, len(rows), 4):
                    for col, (_, a) in zip(st.columns(4), rows[i:i + 4]):
                        bits = [x for x in (a["position"] if isinstance(a["position"], str) else None,
                                            None if pd.isna(a["social_followers"]) else f'{a["social_followers"]:,.0f} followers',
                                            _count(_nd.get(a["id"], 0), "deal") if _nd.get(a["id"], 0) else None) if x]
                        with col.container(border=True):
                            st.markdown(f'<div style="display:flex;gap:.7rem;align-items:center">{avatar(a["name"], tid, 44)}'
                                        f'<div><div style="font-weight:700;color:#ede5e0">{a["name"]}</div>'
                                        f'<div style="color:#b9d1f0;font-size:.78rem">{" · ".join(bits)}</div></div></div>', unsafe_allow_html=True)
                            st.button("Open profile", key=f"tp_ath_{a['id']}", on_click=_open_athlete, args=(a["name"],), width="stretch")
        with pt_[4]:
            if t_arena.empty:
                st.info("No arena on record for this team yet.")
            else:
                arena_panel(t_arena.iloc[0], name)
        with pt_[5]:
            ch = views_chart(name)
            if ch is None:
                st.info("No fan-interest data for this team yet.")
            else:
                explain(f"People opened <b>{name}</b>'s Wikipedia page about <b>{_v30:,.0f} times a day</b> over the last 30 days"
                        + (f", {'up' if _vch >= 0 else 'down'} {abs(_vch):.0f}% on the 30 days before" if _vch is not None else "")
                        + ". It is a free, public signal of how much attention a team is getting. Interest usually peaks in season and around big news.")
                st.altair_chart(ch, width="stretch")
                st.caption("Weekly average of daily page views. Source: Wikimedia (official, human traffic only).")
        with pt_[6]:
            _n = view["news_items"][view["news_items"]["entity"] == name] if not view["news_items"].empty else view["news_items"]
            news_cards(_n, "tp")
        if t["note"]:
            st.caption(t["note"])


# ---------------------------------------------------------------- athlete profile
if PAGE == "Athlete profile":
    av = view["athletes"]
    if av.empty:
        st.info("No athletes match the current filters.")
    else:
        _opts = av["name"].tolist()
        _target = st.session_state.pop("_athlete_target", None)
        if _target in _opts:
            st.session_state["profile_athlete"] = _target
        name = st.selectbox("Athlete", _opts, key="profile_athlete", label_visibility="collapsed")
        a = av[av["name"] == name].iloc[0]
        aid = a["id"]
        _team = teams_df[teams_df["id"] == a["team_id"]]["name"]
        _profile_head(name, _team.iloc[0] if len(_team) else None, a["position"],
                      label_tier(a), mark=avatar(name, a["team_id"], 72))
        _pg = image_page(name)
        st.markdown(f"<span style='font-size:.8rem'>[Source]({a['source_url']})" + (f" · [Photo: Wikipedia]({_pg})" if _pg else "") + "</span>",
                    unsafe_allow_html=True)
        a_deals = view["athlete_deals"][view["athlete_deals"]["athlete_id"] == aid]
        a_cited = view["athlete_cited_values"][view["athlete_cited_values"]["athlete_id"] == aid]
        a_ties = view["athlete_city_ties"][view["athlete_city_ties"]["athlete_id"] == aid]
        _est = None
        try:
            _assump = load_assumptions()
            with sqlite3.connect(DB_PATH) as conn:
                _vi = pd.read_sql_query("SELECT * FROM athlete_value_inputs WHERE athlete_id = ?", conn, params=(aid,))
            if not _vi.empty:
                _est = estimate_table(_vi, _assump).iloc[0]
        except Exception:  # noqa: BLE001
            _assump = None
        _has_est = _est is not None and bool(_est["methods_used"])
        _v30, _vch = _views_30d(name)
        _dv = a_deals["value_usd"].dropna()
        metric_row([
            ("Social followers", None if pd.isna(a["social_followers"]) else f"{int(a['social_followers']):,}",
             "Public follower count as cited in this athlete's source."),
            ("Brand deals on record", len(a_deals) or None),
            ("Reported deal value", None if _dv.empty else _short_usd(_dv.sum()), "Only deals whose price was published."),
            ("Reported salary", None if pd.isna(a["salary_usd"]) else f"${a['salary_usd']:,.0f}", "Only shown when a Reported source gives it."),
            ("Wikipedia views a day", None if _v30 is None else f"{_v30:,.0f}", "Average daily views of this athlete's Wikipedia page, last 30 days."),
            ("Endorsement value a year (ESTIMATE)", _range_text(_est["core_low"], _est["core_high"]) if _has_est else None,
             "RISE's estimated range for yearly off-court earning power. Not salary, not net worth. See the Endorsement value tab."),
        ])
        at_ = st.tabs(["Deals", "Endorsement value", "City ties", "Fan interest", "News"])
        with at_[0]:
            if a_deals.empty:
                st.info("No brand deals on record for this athlete yet.")
            else:
                inds = a_deals.groupby("industry").size().sort_values(ascending=False)
                explain(f"<b>{name}</b> has {_count(len(a_deals), 'brand deal')} on record across {_count(len(inds), 'industry')}, "
                        f"most of them in <b>{inds.index[0]}</b>. "
                        + (f"{_count(len(_dv), 'deal')} came with a published price." if len(_dv) else
                           "Brands rarely publish what they pay, so cards show a price only when one was reported."))
                c1, c2 = st.columns([1, 1.4], gap="large")
                with c1:
                    st.markdown("#### By industry")
                    st.altair_chart(_hbar(inds.reset_index(name="deals"), "deals", "industry", "Industry"), width="stretch")
                with c2:
                    st.markdown("#### By type of deal")
                    st.altair_chart(_hbar(a_deals.groupby("deal_type").size().reset_index(name="deals"), "deals", "deal_type", "Type", LIME), width="stretch")
                st.markdown("#### The deals")
                deal_cards(a_deals, "brand", key="ap")
        with at_[1]:
            explain("<b>What this is:</b> an estimate of how much this athlete could earn from brands in a year (endorsements and sponsorships). "
                    "It is <b>not</b> her salary and not her net worth. RISE never gives a single number: each method below produces its own range "
                    "from public information, and the gold box shows where they agree.")
            if not _has_est:
                st.info("There is not enough public information to estimate a range for this athlete yet. "
                        "It needs at least one of: a follower count, a brand deal, or an earnings figure reported by the media.")
            else:
                st.markdown(f'<div class="rise-bigs" style="grid-template-columns:1fr 1fr;margin-bottom:.8rem">'
                            f'<div><div class="n">{_range_text(_est["core_low"], _est["core_high"])}</div><div class="l">Most likely range a year</div></div>'
                            f'<div><div class="n" style="color:#ede5e0">{_range_text(_est["wide_low"], _est["wide_high"])}</div>'
                            f'<div class="l">Widest range across all methods</div></div></div>'.replace("$", "&#36;"), unsafe_allow_html=True)
                st.markdown("#### How each method gets there")
                st.markdown(range_bars([(METHOD_NAMES[m][0], _est[f"{m}_low"], _est[f"{m}_high"], METHOD_NAMES[m][1])
                                        for m in ("cited_media", "deals", "social", "attention")]), unsafe_allow_html=True)
                st.caption("The most likely range is the middle of the methods. The multipliers and their sources are on the Athlete value page.")
            if not a_cited.empty:
                st.markdown("#### Earnings figures published by the media")
                st.caption("Exactly as each outlet reported them. Some cover salary plus endorsements, others endorsements only.")
                st.markdown('<div class="rise-items">' + "".join(
                    f'<div class="rise-item"><div class="t"><a href="{c["source_url"]}" target="_blank">{c["outlet"] if "outlet" in c and isinstance(c["outlet"], str) else "Reported figure"}</a>'
                    f'<span class="sub">{cap(c["metric"]) if isinstance(c.get("metric"), str) else ""}</span></div>'
                    f'<div class="f"><b style="font-size:1.25rem">{_short_usd(c["value_usd"])}</b></div>'
                    f'<div class="m">{label_tier(c)} · <a href="{c["source_url"]}" target="_blank">source</a></div></div>'
                    for _, c in a_cited.dropna(subset=["value_usd"]).iterrows()).replace("$", "&#36;") + "</div>", unsafe_allow_html=True)
        with at_[2]:
            if a_ties.empty:
                st.info("No city ties on record for this athlete yet.")
            else:
                order = {"current team": 0, "hometown": 1, "college": 2, "past team": 3}
                names_ = {"current team": "Plays here now", "hometown": "Hometown", "college": "College", "past team": "Played here before"}
                ties = a_ties.assign(_o=a_ties["tie_type"].map(order)).sort_values("_o")
                explain(f"The places <b>{name}</b> is connected to. A brand running a local campaign gets more from an athlete with real ties to that city.")
                pts = []
                for _, r in ties.iterrows():
                    pos = locate_city(r["city"], name)
                    if pos:
                        pts.append({"lat": pos[0], "lon": pos[1], "size": 60000 if r["tie_type"] in ("current team", "hometown") else 35000})
                m1, m2 = st.columns([1.6, 1], gap="large")
                with m1:
                    if pts:
                        try:
                            st.map(pd.DataFrame(pts), latitude="lat", longitude="lon", size="size", color="#e2b354", height=380)
                        except TypeError:
                            st.map(pd.DataFrame(pts), latitude="lat", longitude="lon", size="size", color="#e2b354")
                        st.caption("Dots mark the city centre. Larger dots are where she plays now and her hometown.")
                    else:
                        st.caption("These cities are not on the map yet.")
                with m2:
                    st.markdown('<div class="rise-items" style="grid-template-columns:1fr">' + "".join(
                        f'<div class="rise-item"><div class="t">{r["city"]}<span class="sub">{names_.get(r["tie_type"], cap(r["tie_type"]))}</span></div>'
                        f'<div class="m">{label_tier(r)} · <a href="{r["source_url"]}" target="_blank">source</a></div></div>'
                        for _, r in ties.iterrows()) + "</div>", unsafe_allow_html=True)
        with at_[3]:
            ch = views_chart(name)
            if ch is None:
                st.info("No fan-interest data for this athlete yet.")
            else:
                explain(f"People opened <b>{name}</b>'s Wikipedia page about <b>{_v30:,.0f} times a day</b> over the last 30 days"
                        + (f", {'up' if _vch >= 0 else 'down'} {abs(_vch):.0f}% on the 30 days before" if _vch is not None else "")
                        + ". It is a free, public signal of how much attention she is getting right now.")
                st.altair_chart(ch, width="stretch")
                st.caption("Weekly average of daily page views. Source: Wikimedia (official, human traffic only).")
        with at_[4]:
            _n = view["news_items"][view["news_items"]["entity"] == name] if not view["news_items"].empty else view["news_items"]
            news_cards(_n, "ap")


# ---------------------------------------------------------------- add or edit data
if PAGE == "Add or edit data":
    st.markdown(
        "Pick a table, type into the grid, then click **Check and save**. Use the **+** at the bottom of the grid to "
        "add a row. Every row needs a **source link** and a **label**. Leave a cell blank when you don't know the "
        "value; never guess. Rows that break a rule are listed and **nothing is saved** until they're fixed.")
    order = [t_.name for t_ in load_order()]
    tname = st.selectbox("Table", order, index=order.index("teams"), key="edit_table",
                         help="Add teams before owners and deals, and athletes before athlete deals.")
    table = TABLES[tname]
    csv_path = DATA_DIR / f"{tname}.csv"
    raw = pd.read_csv(csv_path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    raw = raw.reindex(columns=table.all_columns, fill_value="")

    ecfg = {"id": st.column_config.TextColumn("id", required=True, help="Any unique code, e.g. T-CHI or D-0001")}
    if table.has_common:
        ecfg["label"] = st.column_config.SelectboxColumn("label", options=list(LABELS), required=True)
        ecfg["source_url"] = st.column_config.TextColumn("source_url", required=True, help="Link to where you found it")
        for dcol in ("as_of_date", "source_date"):
            ecfg[dcol] = st.column_config.TextColumn(dcol, help="YYYY-MM-DD")
    for col, opts in table.enums.items():
        ecfg[col] = st.column_config.SelectboxColumn(col, options=list(opts), required=col in table.required)
    for col, ref in table.foreign_keys.items():
        ecfg[col] = st.column_config.SelectboxColumn(col, options=sorted(data[ref]["id"].tolist()),
                                                     help=f"Pick an id from the {ref} table")
    for col in table.dates:
        ecfg.setdefault(col, st.column_config.TextColumn(col, help="YYYY-MM-DD"))
    for col in table.numeric:
        ecfg[col] = st.column_config.TextColumn(col, help="Plain number, e.g. 250000000. Leave blank if not disclosed.")

    edited = st.data_editor(raw, num_rows="dynamic", column_config=ecfg, hide_index=True, width="stretch",
                            key=f"editor_{tname}")
    st.caption("Labels: Confirmed = primary source (team, league, filing). Reported = credible media. "
               "ESTIMATE = your own estimate; explain it in the note. Dates are YYYY-MM-DD.")

    if st.button("Check and save", type="primary"):
        known = {n: set(df["id"]) for n, df in data.items()}
        problems, clean_rows, seen_ids = [], [], set()
        for i, r in edited.iterrows():
            rd = {c: ("" if r.get(c) is None or pd.isna(r.get(c)) else str(r.get(c)).strip()) for c in table.all_columns}
            if all(v == "" for v in rd.values()):
                continue
            row, errs = validate_row(table, rd, known)
            if row and row["id"] in seen_ids:
                errs = [f"duplicate id {row['id']!r}"]
            if errs:
                problems.append({"row": len(clean_rows) + len(problems) + 1, "id": rd["id"], "problem": "; ".join(errs)})
            else:
                seen_ids.add(row["id"])
                clean_rows.append(rd)
        if problems:
            st.error(f"{len(problems)} row(s) need fixing. Nothing was saved.")
            listing(pd.DataFrame(problems), key="t25")
        else:
            with csv_path.open("w", newline="", encoding="utf-8") as f:
                w_ = csv.DictWriter(f, fieldnames=table.all_columns)
                w_.writeheader()
                w_.writerows(clean_rows)
            rep = load_all()
            read_table.clear()
            if rep.ok:
                st.success(f"Saved {len(clean_rows)} row(s) to {tname}. Every page now uses the new data.")
            else:
                st.warning(f"Saved {tname}, but {len(rep.rejected)} row(s) in other tables are now rejected "
                           "(for example, they point to a row you removed). See Data checks.")

    with st.expander("Remove the fictional EXAMPLE rows"):
        st.markdown("Deletes every row whose id starts with `EX-` from all tables. Do this once you start adding real data.")
        if st.checkbox("Yes, delete all EXAMPLE rows", key="rm_ex_ok") and st.button("Delete EXAMPLE rows"):
            removed = 0
            for t_ in load_order():
                pth = DATA_DIR / f"{t_.name}.csv"
                df_ = pd.read_csv(pth, dtype=str, keep_default_na=False, encoding="utf-8-sig")
                keep = df_[~df_["id"].str.upper().str.startswith("EX-")]
                removed += len(df_) - len(keep)
                keep.to_csv(pth, index=False)
            load_all()
            read_table.clear()
            st.success(f"Removed {removed} EXAMPLE row(s). Click Reload data to refresh the page.")

    with st.expander("Prefer a spreadsheet?"):
        st.markdown("Each table is a CSV file in the `data` folder. Open one in Google Sheets (File → Import → Upload), "
                    "edit it without renaming the header row, download it as CSV, save it back under the same name, "
                    "then click **Reload data**.")


# ---------------------------------------------------------------- install update
if PAGE == "Install update":
    st.markdown("When Claude sends you an update file (a `.zip`), download it, then choose it here. RISE installs it for "
                "you. There is nothing to unzip or drag. Every file it replaces is backed up first in a `backups` folder.")
    up = st.file_uploader("Update file", type=["zip"], key="update_zip")
    if up is not None:
        raw_zip = up.getvalue()
        try:
            will, refused = plan_update(raw_zip)
        except Exception:  # noqa: BLE001
            will, refused = [], []
            st.error("That file isn't a valid zip.")
        if will:
            data_files = [f for f in will if f.startswith("data/")]
            code_files = [f for f in will if not f.startswith("data/")]
            st.markdown(f"This update contains **{len(will)} file(s)**: {len(data_files)} data file(s) and "
                        f"{len(code_files)} app file(s).")
            with st.expander("See the files"):
                st.write(will)
            if refused:
                st.warning(f"{len(refused)} item(s) in the zip are not RISE files and will be skipped.")
            if data_files:
                st.warning("This update replaces data tables. Rows you typed into those tables yourself will be "
                           "replaced (a backup copy is kept).")
            if st.button("Install update", type="primary"):
                result = install_update(raw_zip)
                rep = load_all()
                read_table.clear()
                st.success(f"Installed {len(result['installed'])} file(s)."
                           + (f" Backup saved in {result['backup_dir']}." if result["backup_dir"] else ""))
                if not rep.ok:
                    st.warning(f"{len(rep.rejected)} data row(s) were rejected. See Data checks.")
                if code_files:
                    st.info("App files changed. Refresh this browser tab. If anything looks off, close RISE and start it again.")
                if "requirements.txt" in result["installed"]:
                    st.info("This update may need new components. Close RISE and start it again with Start RISE.")
        elif up is not None and not will:
            st.error("No RISE files found in that zip, so nothing was installed.")


# ---------------------------------------------------------------- footer (shown under every page)
st.divider()
st.caption("For information only. Not financial, investment, or legal advice.")
st.caption("RISE internal prototype · data entered by hand from public sources · every number carries a source and a label.")
