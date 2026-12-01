"""Wikipedia pageviews (Wikimedia Analytics API, CC0) -> data/fan_interest.csv.

- Official API only, one request at a time with a pause, and it waits when the server says to.
- Wikimedia asks for a descriptive User-Agent with a way to reach you; pass your contact (email or site).
- Articles to track are listed in data/wikipedia_titles.csv (entity,article_title).
"""

from __future__ import annotations

import csv
import re
import time
from datetime import date
from pathlib import Path
from urllib.parse import quote

import requests

from .tables import TABLES

ROOT = Path(__file__).resolve().parent.parent
TITLES_CSV = ROOT / "data" / "wikipedia_titles.csv"
FAN_CSV = ROOT / "data" / "fan_interest.csv"
API = ("https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/en.wikipedia/all-access/user/"
       "{title}/daily/{start}/{end}")
PAUSE_SECONDS = 0.4
MAX_RETRIES = 5


def user_agent(contact: str | None) -> str:
    who = f"contact: {contact}" if contact else "no contact given"
    return f"RISE-prototype/0.1 (internal women's sports research; {who})"


def slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-").lower()[:60]


def fetch_title(session: requests.Session, title: str, start: date, end: date) -> tuple[str, list[dict]]:
    url = API.format(title=quote(title.replace(" ", "_"), safe=""), start=start.strftime("%Y%m%d"), end=end.strftime("%Y%m%d"))
    for attempt in range(MAX_RETRIES):
        r = session.get(url, timeout=30)
        if r.status_code == 429:
            ra = r.headers.get("Retry-After", "")
            time.sleep(min(int(ra) if ra.isdigit() else 2 ** (attempt + 2), 60))
            continue
        if r.status_code == 404:
            return url, []
        r.raise_for_status()
        return url, r.json().get("items", [])
    raise RuntimeError(f"Wikimedia kept rate-limiting: {title}")


def load_titles(path: Path = TITLES_CSV) -> list[dict]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8-sig") as f:
        return [r for r in csv.DictReader(f) if (r.get("article_title") or "").strip()]


def update_pageviews(start: date, end: date, contact: str | None = None, titles_path: Path = TITLES_CSV,
                     fan_path: Path = FAN_CSV, session=None, progress=None) -> dict:
    """Fetch daily views for every listed article and merge them into fan_interest.csv."""
    s = session or requests.Session()
    s.headers["User-Agent"] = user_agent(contact)
    titles = load_titles(titles_path)
    today = date.today().isoformat()
    new_rows: dict[str, dict] = {}
    missing: list[str] = []
    for i, t in enumerate(titles):
        entity, title = t["entity"].strip(), t["article_title"].strip()
        if progress:
            progress(i, len(titles), entity)
        url, items = fetch_title(s, title, start, end)
        if not items:
            missing.append(entity)
        for it in items:
            ts = it["timestamp"]
            day = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}"
            rid = f"WP-{slug(entity)}-{ts[:8]}"
            new_rows[rid] = {"id": rid, "entity": entity, "metric": "wikipedia_pageviews", "date": day,
                             "value": str(it["views"]), "as_of_date": day, "source_url": url, "source_date": today,
                             "label": "Confirmed",
                             "note": f"Wikimedia Analytics API (CC0); en.wikipedia article '{title}'; human traffic"}
        time.sleep(PAUSE_SECONDS)

    cols = TABLES["fan_interest"].all_columns
    existing: list[dict] = []
    if fan_path.exists():
        with fan_path.open(newline="", encoding="utf-8-sig") as f:
            existing = list(csv.DictReader(f))
    merged, updated = [], 0
    for r in existing:
        if r["id"] in new_rows:
            merged.append(new_rows.pop(r["id"]))
            updated += 1
        else:
            merged.append(r)
    added = len(new_rows)
    merged.extend(new_rows.values())
    with fan_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in merged:
            w.writerow({c: r.get(c, "") for c in cols})
    return {"added": added, "updated": updated, "articles": len(titles), "missing": missing}


# ---------------------------------------------------------------- keep the views fresh without anyone clicking
LAST_TRY = ROOT / "data" / "_pageviews_last_try.txt"
READY_FLAG = ROOT / "data" / "_pageviews_ready.flag"
CONTACT_FILE = ROOT / "data" / "_pageviews_contact.txt"
_worker = None


def latest_day(fan_path: Path = FAN_CSV) -> date | None:
    """The most recent day of pageviews on file."""
    if not fan_path.exists():
        return None
    best = None
    with fan_path.open(newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            if r.get("metric") == "wikipedia_pageviews" and r.get("date"):
                if best is None or r["date"] > best:
                    best = r["date"]
    return date.fromisoformat(best) if best else None


def save_contact(contact: str) -> None:
    try:
        CONTACT_FILE.write_text(contact.strip())
    except Exception:  # noqa: BLE001
        pass


def _saved_contact() -> str:
    try:
        return CONTACT_FILE.read_text().strip() or "internal research tool"
    except Exception:  # noqa: BLE001
        return "internal research tool"


def start_background_update(min_hours_between_tries: float = 6) -> bool:
    """If the views on file are behind yesterday, fetch the missing days in the background.

    Returns True when a fetch was started. When it finishes with new rows it leaves READY_FLAG so the app
    knows to reload. Wikipedia publishes one count per article per day, so this is as fresh as the data gets.
    """
    import threading
    from datetime import datetime, timedelta

    global _worker
    if _worker is not None and _worker.is_alive():
        return False
    end = date.today() - timedelta(days=1)
    have = latest_day()
    if have is not None and have >= end:
        return False
    try:
        last = datetime.fromisoformat(LAST_TRY.read_text().strip())
        if datetime.now() - last < timedelta(hours=min_hours_between_tries):
            return False
    except Exception:  # noqa: BLE001
        pass
    try:
        LAST_TRY.write_text(datetime.now().isoformat(timespec="seconds"))
    except Exception:  # noqa: BLE001
        return False
    start = (have + timedelta(days=1)) if have else end - timedelta(days=89)

    def run():
        try:
            res = update_pageviews(start, end, _saved_contact())
            if res["added"] or res["updated"]:
                READY_FLAG.write_text("1")
        except Exception:  # noqa: BLE001  (offline: try again later)
            pass

    _worker = threading.Thread(target=run, daemon=True)
    _worker.start()
    return True


def take_ready_flag() -> bool:
    """True once after a background update finished with new rows."""
    if READY_FLAG.exists():
        try:
            READY_FLAG.unlink()
        except Exception:  # noqa: BLE001
            pass
        return True
    return False


# ---------------------------------------------------------------- pictures (one small request, in the background)
IMAGES_CSV = ROOT / "data" / "images.csv"
IMAGES_TRY = ROOT / "data" / "_images_last_try.txt"
_img_worker = None


def start_images_update(min_hours_between_tries: float = 1) -> bool:
    """Ask Wikipedia which picture sits on each team's and athlete's page, and save the links to data/images.csv.

    Pictures are shown by link; no image file is downloaded. Runs only when some are missing.
    """
    import threading
    from datetime import datetime, timedelta

    global _img_worker
    if _img_worker is not None and _img_worker.is_alive():
        return False
    titles = load_titles()
    have = {}
    if IMAGES_CSV.exists():
        with IMAGES_CSV.open(newline="", encoding="utf-8-sig") as f:
            have = {r["entity"]: r for r in csv.DictReader(f)}
    if titles and all(t["entity"].strip() in have for t in titles):
        return False
    try:
        last = datetime.fromisoformat(IMAGES_TRY.read_text().strip())
        if datetime.now() - last < timedelta(hours=min_hours_between_tries):
            return False
    except Exception:  # noqa: BLE001
        pass
    try:
        IMAGES_TRY.write_text(datetime.now().isoformat(timespec="seconds"))
    except Exception:  # noqa: BLE001
        return False

    def run():
        try:
            s = requests.Session()
            s.headers["User-Agent"] = user_agent(_saved_contact())
            by_title = {t["article_title"].strip(): t["entity"].strip() for t in titles}
            names = list(by_title)
            for i in range(0, len(names), 40):
                r = s.get("https://en.wikipedia.org/w/api.php", timeout=30, params={
                    "action": "query", "format": "json", "prop": "pageimages|info", "inprop": "url", "piprop": "thumbnail",
                    "pithumbsize": "320", "pilimit": "50", "pilicense": "any", "redirects": "1", "titles": "|".join(names[i:i + 40])})
                r.raise_for_status()
                q = r.json().get("query", {})
                back = {n["to"]: n["from"] for n in q.get("normalized", [])}
                back.update({n["to"]: back.get(n["from"], n["from"]) for n in q.get("redirects", [])})
                for pg in q.get("pages", {}).values():
                    ent = by_title.get(back.get(pg.get("title"), pg.get("title")))
                    if ent:
                        have[ent] = {"entity": ent, "image_url": (pg.get("thumbnail") or {}).get("source", ""),
                                     "page_url": pg.get("fullurl", ""), "credit": "Wikipedia / Wikimedia Commons"}
                time.sleep(1)
            with IMAGES_CSV.open("w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=["entity", "image_url", "page_url", "credit"])
                w.writeheader()
                w.writerows(have.values())
            READY_FLAG.write_text("1")
        except Exception:  # noqa: BLE001  (offline or busy: try again tomorrow)
            pass

    _img_worker = threading.Thread(target=run, daemon=True)
    _img_worker.start()
    return True


def _image_query(names: list) -> dict:
    return {"action": "query", "format": "json", "prop": "pageimages|info", "inprop": "url", "piprop": "thumbnail",
            "pithumbsize": "320", "pilimit": "50", "pilicense": "any", "redirects": "1", "titles": "|".join(names)}


def _read_image_reply(query: dict, by_title: dict, have: dict) -> None:
    back = {n["to"]: n["from"] for n in query.get("normalized", [])}
    back.update({n["to"]: back.get(n["from"], n["from"]) for n in query.get("redirects", [])})
    for pg in query.get("pages", {}).values():
        ent = by_title.get(back.get(pg.get("title"), pg.get("title")))
        if ent:
            have[ent] = {"entity": ent, "image_url": (pg.get("thumbnail") or {}).get("source", ""),
                         "page_url": pg.get("fullurl", ""), "credit": "Wikipedia / Wikimedia Commons"}


def fetch_images_in_browser() -> int:
    """The shared web page asks Wikipedia for the picture links itself, from the visitor's browser. Returns how many it got."""
    import json
    from urllib.parse import urlencode

    from pyodide.http import open_url      # only exists when running inside a web page

    titles = load_titles()
    by_title = {t["article_title"].strip(): t["entity"].strip() for t in titles}
    names, have = list(by_title), {}
    for i in range(0, len(names), 40):
        q = _image_query(names[i:i + 40])
        q["origin"] = "*"                   # lets a web page read Wikipedia's reply
        _read_image_reply(json.loads(open_url("https://en.wikipedia.org/w/api.php?" + urlencode(q)).read()).get("query", {}), by_title, have)
    if have:
        with IMAGES_CSV.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["entity", "image_url", "page_url", "credit"])
            w.writeheader()
            w.writerows(have.values())
    return sum(1 for v in have.values() if v["image_url"])
