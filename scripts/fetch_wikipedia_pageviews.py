"""Pull daily Wikipedia pageviews into data/fan_interest.csv.

Source: Wikimedia Analytics REST API (pageviews data is CC0).
  https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/...

Rules followed:
- A descriptive User-Agent with contact info is REQUIRED by Wikimedia. Pass --contact
  (or set RISE_CONTACT) with an email or URL you control.
- Gentle rate: one request at a time with a pause between titles; backs off on HTTP 429.
- Only human traffic (agent=user), all access methods.

Titles come from data/wikipedia_titles.csv (columns: entity,article_title).
Rows are written to data/fan_interest.csv (the CSV stays the source of truth). Re-running
updates existing days instead of duplicating them. Then run scripts/load_data.py.

Usage:
  python scripts/fetch_wikipedia_pageviews.py --contact you@yourdomain.com
  python scripts/fetch_wikipedia_pageviews.py --contact you@yourdomain.com --start 2026-10-01 --end 2026-10-31
  python scripts/fetch_wikipedia_pageviews.py --contact you@yourdomain.com --dry-run
"""

from __future__ import annotations

import argparse
import csv
import os
import re
import sys
import time
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import quote

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from rise.tables import TABLES  # noqa: E402

API = "https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/en.wikipedia/all-access/user/{title}/daily/{start}/{end}"
TITLES_CSV = ROOT / "data" / "wikipedia_titles.csv"
FAN_CSV = ROOT / "data" / "fan_interest.csv"
PAUSE_SECONDS = 0.5   # polite pacing between requests
MAX_RETRIES = 5


def slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-").lower()[:60]


def fetch_title(session: requests.Session, title: str, start: date, end: date) -> tuple[str, list[dict]]:
    url = API.format(
        title=quote(title.replace(" ", "_"), safe=""),
        start=start.strftime("%Y%m%d"),
        end=end.strftime("%Y%m%d"),
    )
    for attempt in range(MAX_RETRIES):
        r = session.get(url, timeout=30)
        if r.status_code == 429:
            retry_after = r.headers.get("Retry-After", "")
            wait = int(retry_after) if retry_after.isdigit() else 2 ** (attempt + 2)
            print(f"  rate limited by Wikimedia, waiting {wait}s (attempt {attempt + 1}/{MAX_RETRIES})")
            time.sleep(wait)
            continue
        if r.status_code == 404:
            print(f"  no data for {title!r} (check the exact article title)")
            return url, []
        r.raise_for_status()
        return url, r.json().get("items", [])
    raise RuntimeError(f"gave up after {MAX_RETRIES} retries: {title}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--contact", default=os.environ.get("RISE_CONTACT"),
                    help="email or URL for the User-Agent (required by Wikimedia); or set RISE_CONTACT")
    today = date.today()
    ap.add_argument("--start", default=(today - timedelta(days=30)).isoformat(), help="YYYY-MM-DD (default: 30 days ago)")
    ap.add_argument("--end", default=(today - timedelta(days=1)).isoformat(), help="YYYY-MM-DD (default: yesterday)")
    ap.add_argument("--titles", default=str(TITLES_CSV), help="CSV with entity,article_title")
    ap.add_argument("--dry-run", action="store_true", help="print what would be written, don't change the CSV")
    args = ap.parse_args()

    if not args.contact:
        ap.error("--contact is required (Wikimedia asks for contact info in the User-Agent)")
    start, end = date.fromisoformat(args.start), date.fromisoformat(args.end)
    if start > end:
        ap.error("--start must be on or before --end")

    session = requests.Session()
    session.headers["User-Agent"] = f"RISE-prototype/0.1 (internal research; contact: {args.contact})"

    with open(args.titles, newline="", encoding="utf-8-sig") as f:
        titles = [r for r in csv.DictReader(f) if (r.get("article_title") or "").strip()]

    fetched_on = today.isoformat()
    new_rows: dict[str, dict] = {}
    for i, t in enumerate(titles):
        entity, title = t["entity"].strip(), t["article_title"].strip()
        print(f"[{i + 1}/{len(titles)}] {entity}: {title}")
        url, items = fetch_title(session, title, start, end)
        for it in items:
            day = date(int(it["timestamp"][:4]), int(it["timestamp"][4:6]), int(it["timestamp"][6:8])).isoformat()
            rid = f"WP-{slug(entity)}-{day.replace('-', '')}"
            new_rows[rid] = {
                "id": rid, "entity": entity, "metric": "wikipedia_pageviews", "date": day,
                "value": str(it["views"]), "as_of_date": day, "source_url": url,
                "source_date": fetched_on, "label": "Confirmed",
                "note": f"Wikimedia Analytics API (CC0); en.wikipedia article '{title}'; agent=user; all-access",
            }
        time.sleep(PAUSE_SECONDS)

    cols = TABLES["fan_interest"].all_columns
    existing: list[dict] = []
    if FAN_CSV.exists():
        with FAN_CSV.open(newline="", encoding="utf-8-sig") as f:
            existing = list(csv.DictReader(f))
    updated = 0
    merged = []
    for r in existing:
        if r["id"] in new_rows:
            merged.append(new_rows.pop(r["id"]))
            updated += 1
        else:
            merged.append(r)
    added = len(new_rows)
    merged.extend(new_rows.values())

    print(f"\n{added} new rows, {updated} updated rows")
    if args.dry_run:
        print("dry run: data/fan_interest.csv not changed")
        return 0
    with FAN_CSV.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in merged:
            w.writerow({c: r.get(c, "") for c in cols})
    print(f"wrote {FAN_CSV}. Next: python scripts/load_data.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
