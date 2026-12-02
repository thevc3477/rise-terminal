"""One-time pull of the full history: daily Wikipedia page views since 2015 and past seasons' game calendars.

    python3 scripts/backfill.py

Safe to run again: pages already saved are skipped. Progress goes to ~/rise/logs/backfill.txt.
Page views come from Wikimedia's public page-view API; calendars from Wikipedia season pages (dates only).
The history is kept in ~/rise/data, outside the app's own tables, because it is large and never changes.
"""

from __future__ import annotations

import csv
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from rise.pageviews import fetch_title, load_titles, user_agent      # noqa: E402
from rise.schedule import update_games                                # noqa: E402

OUT = Path.home() / "rise" / "data"
HISTORY, SOURCES = OUT / "pageviews_history.csv", OUT / "pageviews_history_sources.csv"
LOG = Path.home() / "rise" / "logs" / "backfill.txt"
FIRST_DAY = date(2015, 7, 1)          # the page-view API has nothing earlier


def say(msg: str) -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    line = f"{datetime.now().isoformat(timespec='seconds')}  {msg}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def earliest_recent() -> date:
    """The first day already in the app's own fan interest table: the history stops the day before."""
    first = None
    with (ROOT / "data" / "fan_interest.csv").open(newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            if r["metric"] == "wikipedia_pageviews" and (first is None or r["date"] < first):
                first = r["date"]
    return date.fromisoformat(first) if first else date.today()


def pull_pageviews() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    done = set()
    if SOURCES.exists():
        with SOURCES.open(newline="", encoding="utf-8") as f:
            done = {r["entity"] for r in csv.DictReader(f)}
    end = earliest_recent() - timedelta(days=1)
    titles = [t for t in load_titles() if t["entity"] not in done]
    say(f"page views: {len(done)} pages already saved, {len(titles)} to fetch, {FIRST_DAY} to {end}")
    s = requests.Session()
    s.headers["User-Agent"] = user_agent(None)
    new_hist, new_src = not HISTORY.exists(), not SOURCES.exists()
    with HISTORY.open("a", newline="", encoding="utf-8") as fh, SOURCES.open("a", newline="", encoding="utf-8") as fs:
        wh, ws = csv.writer(fh), csv.writer(fs)
        if new_hist:
            wh.writerow(["entity", "date", "views"])
        if new_src:
            ws.writerow(["entity", "article_title", "first_day", "last_day", "days", "source_url", "as_of_date", "label", "note"])
        for i, t in enumerate(titles, 1):
            try:
                url, items = fetch_title(s, t["article_title"], FIRST_DAY, end)
            except Exception as e:  # noqa: BLE001
                say(f"page views: {t['entity']}: FAILED ({type(e).__name__}: {e}); run again later to retry")
                continue
            days = [(it["timestamp"][:4] + "-" + it["timestamp"][4:6] + "-" + it["timestamp"][6:8], int(it["views"])) for it in items]
            for d, v in days:
                wh.writerow([t["entity"], d, v])
            ws.writerow([t["entity"], t["article_title"], days[0][0] if days else "", days[-1][0] if days else "", len(days), url,
                         date.today().isoformat(), "Confirmed", "Wikimedia Analytics API (CC0); human traffic"])
            fh.flush(); fs.flush()
            say(f"page views: {i}/{len(titles)} {t['entity']}: {len(days):,} days")
            time.sleep(1.0)


def pull_calendars() -> None:
    years = list(range(2015, date.today().year))
    say(f"calendars: seasons {years[0]} to {years[-1]}")
    out = update_games(years=years, progress=say)
    say(f"calendars: {out['games']:,} games on file from {out['pages']} season pages read this run; "
        f"{len(out['missing'])} page(s) had no calendar RISE could read")


if __name__ == "__main__":
    only_calendars = "calendars" in sys.argv[1:]            # python3 scripts/backfill.py calendars  -> skip the page views
    say("START history pull" + (" (calendars only)" if only_calendars else ""))
    try:
        if not only_calendars:
            pull_pageviews()
        pull_calendars()
        say("DONE.")
    except Exception as e:  # noqa: BLE001
        say(f"STOPPED: {type(e).__name__}: {e}. Run the same command again to carry on from here.")
        raise
