"""News collector: pull headlines from publishers' RSS feeds into data/news_items.csv.

Rules:
- RSS/Atom feeds only (the feeds publishers offer for syndication). No page scraping.
- Store the headline, date and link. Never the article text or the feed's description.
- Feeds whose terms forbid automatic collection are never pulled (hand entry only), each site's robots.txt is checked
  before every pull, and the feeds are checked at most once every 3 hours.
- Keep items about any women's sport, any team or athlete in RISE, or the ad market and sports budgets.
- Every item is labeled Reported (Confirmed for official league press releases) and links to its source.
- Feeds live in data/news_feeds.csv so they can be switched on/off or added without touching code.
"""

from __future__ import annotations

import csv
import hashlib
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlparse

import requests

from .newsintel import is_macro, is_womens_sports, leagues_in
from .sources import tier
from .tables import TABLES
from .validate import validate_row

ROOT = Path(__file__).resolve().parent.parent
FEEDS_CSV = ROOT / "data" / "news_feeds.csv"
NEWS_CSV = ROOT / "data" / "news_items.csv"
LAST_FETCH = ROOT / "data" / "_news_last_fetch.txt"
USER_AGENT = "RISE-news-reader/0.1 (internal research prototype; RSS only)"
OFFICIAL_DOMAINS = ("pr.nba.com",)
FORBIDDEN = "automatic collection not allowed"
MIN_HOURS_BETWEEN_PULLS = 3                 # the feeds are never checked more often than this
CONTACT_FILE = ROOT / ".rise_contact"       # one line: the contact email some government sites require. Stays on this computer.
NEEDS_CONTACT = ("bls.gov", "sec.gov")      # these sites refuse requests that do not name a contact


def contact_email() -> str:
    """First line of ~/rise/contact_email.txt, or of .rise_contact beside the code. Neither file is ever committed."""
    for path in (Path.home() / "rise" / "contact_email.txt", CONTACT_FILE):
        try:
            return path.read_text().strip().splitlines()[0].strip()
        except Exception:  # noqa: BLE001
            continue
    return ""


def headers_for(url: str) -> dict:
    """The contact email is sent only to the government sites that require it, never to anyone else."""
    host = urlparse(url).netloc
    if any(host == d or host.endswith("." + d) for d in NEEDS_CONTACT) and contact_email():
        return {"User-Agent": f"RISE research {contact_email()}"}
    return {}

# First match wins, so the more specific topics come first.
CATEGORY_WORDS: list[tuple[str, tuple[str, ...]]] = [
    ("expansion", ("expansion team", "expansion fee", "expansion bid", "expansion city", "expansion franchise", "wnba expansion",
                   "new franchise", "relocation", "relocate", "relocating")),
    ("valuation", ("valuation", "valued at", "worth $", "most valuable", "revenue")),
    ("ownership", ("owner", "ownership", "stake", "investor", "invests", "sale of", "sale to", "nearing sale", "to sell", "sells", "sold to", "buys", "to buy", "acquire")),
    ("media", ("media rights", "viewership", "ratings", "broadcast", "streaming", "tv deal", "rights deal", "viewers")),
    ("deal", ("sponsor", "partnership", "partners with", "endorsement", "jersey patch", "naming rights", "signs with", "signature shoe",
              "brand deal", "ambassador", "collab", "multiyear deal", "multi-year deal", "campaign")),
    ("athlete", ("salary", "salaries", "contract", "supermax", "cba", "collective bargaining", "highest-paid", "earnings")),
]
BUSINESS = ("deal", "ownership", "expansion", "valuation", "media", "athlete")


@dataclass
class FetchReport:
    added: int = 0
    seen: int = 0
    kept: int = 0
    per_feed: list[dict] = field(default_factory=list)   # {feed, items, kept, added, error}


def load_feeds(path: Path = FEEDS_CSV) -> list[dict]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8-sig") as f:
        return [r for r in csv.DictReader(f) if (r.get("url") or "").strip()]


def _text(el, name: str) -> str:
    for child in el:
        if child.tag.split("}")[-1] == name:
            return (child.text or "").strip()
    return ""


def _link(el) -> str:
    for child in el:
        if child.tag.split("}")[-1] == "link":
            href = child.attrib.get("href")
            if href and child.attrib.get("rel", "alternate") == "alternate":
                return href.strip()
            if child.text and child.text.strip():
                return child.text.strip()
    return ""


def _when(el) -> str:
    for name in ("pubDate", "published", "updated", "date"):
        raw = _text(el, name)
        if not raw:
            continue
        try:
            return parsedate_to_datetime(raw).astimezone(timezone.utc).date().isoformat()
        except Exception:  # noqa: BLE001
            try:
                return datetime.fromisoformat(raw.replace("Z", "+00:00")).date().isoformat()
            except Exception:  # noqa: BLE001
                continue
    return ""


def parse_feed(xml_bytes: bytes) -> list[dict]:
    """Headline, link and date for every item in an RSS or Atom feed. Descriptions are ignored on purpose."""
    root = ET.fromstring(xml_bytes)
    out = []
    for el in root.iter():
        if el.tag.split("}")[-1] in ("item", "entry"):
            title = re.sub(r"\s+", " ", _text(el, "title")).strip()
            link = _link(el)
            if title and link.startswith("http"):
                out.append({"headline": title, "url": link, "date": _when(el), "image": _image(el)})
    return out


def _image(el) -> str:
    """The picture a feed attaches to an item (thumbnail, media, enclosure, or the first image in its blurb)."""
    for child in el.iter():
        tag = child.tag.split("}")[-1]
        url = child.attrib.get("url") or child.attrib.get("href") or ""
        kind = (child.attrib.get("type") or child.attrib.get("medium") or "").lower()
        if tag == "thumbnail" and url.startswith("http"):
            return url
        if tag in ("content", "enclosure") and url.startswith("http") and ("image" in kind or re.search(r"\.(jpe?g|png|webp)(\?|$)", url, re.I)):
            return url
        if tag == "link" and "image" in kind and url.startswith("http"):
            return url
    for child in el.iter():
        if child.tag.split("}")[-1] in ("description", "encoded", "summary", "content") and child.text:
            m = re.search(r'<img[^>]+src=["\'](https?://[^"\']+)', child.text)
            if m:
                return m.group(1)
    return ""


def build_matcher(team_names: list[str], athlete_names: list[str]):
    """Return (is_relevant, find_entity) built from the teams and athletes already in RISE."""
    teams = [t for t in team_names if isinstance(t, str) and t]
    athletes = [a for a in athlete_names if isinstance(a, str) and a]

    def has(text: str, name: str) -> bool:
        return re.search(r"(?<![A-Za-z])" + re.escape(name.lower()) + r"(?![A-Za-z])", text) is not None

    def find_entity(headline: str) -> tuple[str, str]:
        h = headline.lower()
        for t in teams:
            if has(h, t):
                return "team", t
        for a in athletes:
            if has(h, a):
                return "athlete", a
        found = leagues_in(headline)
        if found:
            return "league", found[0]
        if is_womens_sports(headline):
            return "other", "Women's sports"
        if is_macro(headline):
            return "other", "Macro"
        return "league", "WNBA"

    def is_relevant(headline: str) -> bool:
        """Any women's sport, any team or athlete in RISE, or ad-market / sports-budget news."""
        h = headline.lower()
        if is_womens_sports(headline):
            return True
        if is_macro(headline) and ("sport" in h or "sponsor" in h or "advertis" in h or "ad " in h):
            return True
        return any(has(h, n) for n in teams + athletes)

    return is_relevant, find_entity


def categorize(headline: str) -> str:
    """Topic by whole-word match, so 'stakeouts' is not 'stake' and 'soldier' is not 'sold'."""
    h = headline.lower()
    for cat, words in CATEGORY_WORDS:
        for w in words:
            if re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-rt-z])", h):   # allows a plural 's'
                return cat
    return "other"


def _clean_headline(h: str) -> str:
    return h.replace(" ", " ").strip()[:300]


def last_fetch(path: Path = LAST_FETCH) -> datetime | None:
    try:
        return datetime.fromisoformat(path.read_text().strip())
    except Exception:  # noqa: BLE001
        return None


def is_stale(hours: float = 3, path: Path = LAST_FETCH) -> bool:
    """True when the news has not been checked in the last `hours`."""
    when = last_fetch(path)
    return when is None or datetime.now() - when > timedelta(hours=hours)


def mark_fetched(path: Path = LAST_FETCH) -> None:
    try:
        path.write_text(datetime.now().isoformat(timespec="seconds"))
    except Exception:  # noqa: BLE001
        pass


_robots_cache: dict[str, object] = {}


def robots_allows(url: str, session=None, timeout: int = 10) -> bool:
    """Ask the site's robots.txt whether this feed may be collected automatically. No robots.txt means no rule against it."""
    from urllib.robotparser import RobotFileParser

    parts = urlparse(url)
    host = f"{parts.scheme}://{parts.netloc}"
    if host not in _robots_cache:
        rp = RobotFileParser()
        try:
            extra = headers_for(url)
            resp = (session or requests).get(host + "/robots.txt", timeout=timeout, **({"headers": extra} if extra else {}))
            if resp.status_code in (401, 403):
                rp = None                                  # the site refuses robots: treat as not allowed
            elif resp.status_code >= 400:
                rp.parse([])                               # no robots.txt: nothing is disallowed
            else:
                rp.parse(resp.text.splitlines())
        except Exception:  # noqa: BLE001
            rp.parse([])
        _robots_cache[host] = rp
    rp = _robots_cache[host]
    return rp is not None and rp.can_fetch(USER_AGENT, url)


def fetch_news(team_names: list[str], athlete_names: list[str], include_optional: bool = False,
               feeds_path: Path = FEEDS_CSV, news_path: Path = NEWS_CSV, session=None,
               timeout: int = 25) -> FetchReport:
    """Fetch every enabled feed and append new women's sports items to news_items.csv. Returns what happened."""
    report = FetchReport()
    is_relevant, find_entity = build_matcher(team_names, athlete_names)
    table = TABLES["news_items"]

    existing: list[dict] = []
    if news_path.exists():
        with news_path.open(newline="", encoding="utf-8-sig") as f:
            existing = list(csv.DictReader(f))
    known_urls = {r["source_url"] for r in existing}
    by_url = {r["source_url"]: r for r in existing}
    filled = 0
    known_ids = {r["id"] for r in existing}
    known_heads = {r["headline"].strip().lower() for r in existing}

    s = session or requests.Session()
    s.headers["User-Agent"] = USER_AGENT
    today = date.today().isoformat()
    new_rows: list[dict] = []
    feeds = []
    for feed in load_feeds(feeds_path):
        enabled = (feed.get("enabled") or "").strip().lower()
        # never pull a feed whose published terms forbid automatic collection: those are hand entry only
        if enabled == "yes" and (feed.get("terms") or "allowed").strip().lower() != FORBIDDEN:
            feeds.append(feed)

    def download(feed: dict):
        try:
            if not robots_allows(feed["url"], s, timeout):
                return [], "skipped: the site's robots.txt does not allow automatic collection of this feed"
            extra = headers_for(feed["url"])
            host = urlparse(feed["url"]).netloc
            if not extra and any(host.endswith(d) for d in NEEDS_CONTACT):
                return [], "skipped: this site needs a contact email (file .rise_contact is missing)"
            resp = s.get(feed["url"], timeout=timeout, **({"headers": extra} if extra else {}))
            resp.raise_for_status()
            return parse_feed(resp.content), ""
        except Exception as e:  # noqa: BLE001
            return [], str(e)[:120]

    # download the feeds side by side (one request per feed), then process them in order
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(download, feeds))

    for feed, (items, error) in zip(feeds, results):
        entry = {"feed": feed["name"], "items": 0, "kept": 0, "added": 0, "error": error}
        if error:
            report.per_feed.append(entry)
            continue
        entry["items"] = len(items)
        wnba_only = (feed.get("scope") or "").strip().lower() in ("wnba", "all")     # keep every item from this feed
        topic = (feed.get("topic") or "").strip()
        keep_words = [k.strip().lower() for k in (feed.get("keep") or "").split("|") if k.strip()]   # optional: only these subjects
        for it in items:
            head = _clean_headline(it["headline"])
            if not (wnba_only or is_relevant(head)):
                continue
            if keep_words and not any(k in head.lower() for k in keep_words):
                continue
            entry["kept"] += 1
            if it["url"] in known_urls or head.lower() in known_heads:
                # already saved: add its picture if we did not have one
                if it.get("image") and it["url"] in by_url and not (by_url[it["url"]].get("image_url") or "").strip():
                    by_url[it["url"]]["image_url"] = it["image"]
                    filled += 1
                continue
            rid = "N-" + hashlib.sha1(it["url"].encode()).hexdigest()[:10]
            if rid in known_ids:
                continue
            etype, entity = find_entity(head)
            if topic.startswith("Macro") and (etype, entity) == ("league", "WNBA"):
                etype, entity = "other", "Macro"
            elif topic and (etype, entity) == ("league", "WNBA"):
                etype, entity = "other", "Women's sports"
            domain = urlparse(it["url"]).netloc.replace("www.", "")
            row = {"id": rid, "date": it["date"] or today, "headline": head, "category": categorize(head),
                   "entity_type": etype, "entity": entity, "summary": "", "image_url": it.get("image", ""), "tags": topic,
                   "as_of_date": it["date"] or today,
                   "source_url": it["url"], "source_date": it["date"],
                   "label": "Confirmed" if (domain in OFFICIAL_DOMAINS or tier(it["url"]) == "Official") else "Reported",
                   "note": f"Auto-collected from the {feed['name']} feed."}
            clean, errs = validate_row(table, row, {})
            if errs:
                continue
            known_urls.add(it["url"]); known_ids.add(rid); known_heads.add(head.lower())
            new_rows.append(row)
            entry["added"] += 1
        report.per_feed.append(entry)

    report.seen = sum(e["items"] for e in report.per_feed)
    report.kept = sum(e["kept"] for e in report.per_feed)
    report.added = len(new_rows)
    if new_rows or filled:
        with news_path.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=table.all_columns, extrasaction="ignore")
            w.writeheader()
            for r in existing + new_rows:
                w.writerow({c: r.get(c, "") for c in table.all_columns})
    return report


# ---------------------------------------------------------------- check the feeds in the background
NEWS_READY = Path(__file__).resolve().parent.parent / "data" / "_news_ready.flag"
_news_worker = None


def start_background_fetch(team_names: list[str], athlete_names: list[str], minutes: float = MIN_HOURS_BETWEEN_PULLS * 60) -> bool:
    """If the feeds have not been checked in the last `minutes`, check them without holding up the page."""
    import threading

    global _news_worker
    if _news_worker is not None and _news_worker.is_alive():
        return False
    if not is_stale(max(minutes / 60, MIN_HOURS_BETWEEN_PULLS)):
        return False
    mark_fetched()

    def run():
        try:
            rep = fetch_news(team_names, athlete_names, timeout=10)
            mark_fetched()
            if rep.added:
                NEWS_READY.write_text(str(rep.added))
        except Exception:  # noqa: BLE001  (offline: try again next time)
            pass

    _news_worker = threading.Thread(target=run, daemon=True)
    _news_worker.start()
    return True


def take_news_ready() -> bool:
    """True once after a background check added headlines."""
    if NEWS_READY.exists():
        try:
            NEWS_READY.unlink()
        except Exception:  # noqa: BLE001
            pass
        return True
    return False
