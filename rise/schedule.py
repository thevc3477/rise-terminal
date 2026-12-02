"""Game dates from Wikipedia's team season pages, through Wikimedia's official API.

Only the calendar and the gate are taken: date, home or away, opponent, phase, arena and announced attendance.
Attendance is business data. Scores and player statistics on those pages are ignored on purpose: RISE holds no game stats.
Wikipedia text is CC BY-SA 4.0; every row links to the page it came from.
"""

from __future__ import annotations

import csv
import re
import time
from datetime import date, datetime
from pathlib import Path
from urllib.parse import quote

import requests

ROOT = Path(__file__).resolve().parent.parent
GAMES_CSV = ROOT / "data" / "games.csv"
COLUMNS = ["id", "team_id", "team", "date", "home_away", "opponent", "phase", "venue", "attendance", "as_of_date", "source_url", "source_date", "label", "note"]
API = "https://api.wikimedia.org/core/v1/wikipedia/en/page/"
USER_AGENT = "RISE-prototype/0.1 (internal women's sports research; game calendar only)"
MONTHS = {m: i for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July", "August", "September",
                                      "October", "November", "December"], 1)}


# A franchise that played under another name: (first year, last year, name then). Used only to find the right page.
FORMER_NAMES = {"Las Vegas Aces": [(2014, 2017, "San Antonio Stars")], "Dallas Wings": [(2010, 2015, "Tulsa Shock")]}


def page_title(team: dict, year: int):
    """The Wikipedia season page for this team and year, or None when the team did not exist yet."""
    for first, last, name in FORMER_NAMES.get(team["name"], []):
        if first <= year <= last:
            return f"{year} {name} season"
    try:
        if year < int(float(team.get("start_year") or 0)):
            return None
    except ValueError:
        pass
    return f"{year} {team['name']} season"


def parse_games(wikitext: str, year: int) -> list[dict]:
    """[{date, home_away, opponent, phase}] from a '<year> <team> season' page."""
    out = []
    for block in re.split(r"\{\{WNBA game log start", wikitext)[1:]:
        head = block.split("}}", 1)[0].lower()
        body = block.split("{{WNBA game log end", 1)[0]
        phase = "preseason" if "pre-season=yes" in head or "preseason=yes" in head else ("playoffs" if "playoff" in head else "regular season")
        for row in re.split(r"\n\|-", body)[1:]:
            cells = [c.strip() for c in re.split(r"\|\||\n\|", row)[1:]]     # one cell per line (newer pages) or "||" on one line (older)
            if len(cells) < 3:
                continue
            when = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", cells[1])        # "[[Cup|June 4]]" -> "June 4"
            m = re.search(r"\b(" + "|".join(MONTHS) + r")\s+(\d{1,2})\b", when)
            if not m or m.group(1) not in MONTHS:
                continue
            opp = cells[2]
            away = opp.lstrip().startswith("@")
            name = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", opp).replace("@", "").strip()
            name = re.sub(r"<[^>]+>|\{\{[^}]*\}\}|'''?", "", name).strip()
            try:
                d = date(year, MONTHS[m.group(1)], int(m.group(2)))
            except ValueError:
                continue
            venue, crowd = _venue_and_crowd(cells[3:])
            out.append({"date": d.isoformat(), "home_away": "away" if away else "home", "opponent": name[:60], "phase": phase,
                        "venue": venue, "attendance": crowd})
    return out


def _venue_and_crowd(cells: list) -> tuple:
    """The arena and the announced crowd, from the cell written as 'Arena<br>17,274'. Attendance is business data.
    Blank when the page does not give one; a number outside any real arena's range is treated as a typo and left blank."""
    for c in cells:
        m = re.search(r"^(.*?)<br\s*/?>\s*([\d][\d,\.]*)\s*$", c.strip(), flags=re.S)
        if not m:
            continue
        venue = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", m.group(1))
        venue = re.sub(r"<[^>]+>|\{\{[^}]*\}\}|'{2,3}", "", venue).strip()[:80]
        digits = re.sub(r"[,\.]", "", m.group(2))
        n = int(digits) if digits.isdigit() else 0
        return venue, (n if 300 <= n <= 30000 else "")
    return "", ""


def fetch_page(title: str, session=None, tries: int = 4) -> tuple[str, str]:
    """(wikitext, page url). Empty text when the page does not exist. Waits when Wikipedia asks us to slow down."""
    s = session or requests
    url = API + quote(title.replace(" ", "_"), safe="")
    for attempt in range(tries):
        r = s.get(url, headers={"User-Agent": USER_AGENT}, timeout=30)
        if r.status_code == 404:
            return "", ""
        if r.status_code == 429:
            time.sleep(min(60, int(r.headers.get("retry-after") or 20) + 2))
            continue
        r.raise_for_status()
        return r.json().get("source", ""), "https://en.wikipedia.org/wiki/" + quote(title.replace(" ", "_"))
    raise RuntimeError(f"Wikipedia kept asking RISE to slow down for {title!r}")


def update_games(years: list[int] = None, teams_path: Path = None, out_path: Path = GAMES_CSV, session=None, pause: float = 1.5,
                 progress=None) -> dict:
    """Refresh the game calendar for every team, for the given seasons (default: this year and next)."""
    years = years or [date.today().year, date.today().year + 1]
    with (teams_path or ROOT / "data" / "teams.csv").open(newline="", encoding="utf-8-sig") as f:
        teams = list(csv.DictReader(f))
    old = []
    if out_path.exists():
        with out_path.open(newline="", encoding="utf-8-sig") as f:
            old = list(csv.DictReader(f))
    today = date.today().isoformat()
    fresh, pages, missing = [], 0, []
    for year in years:
        for t in teams:
            title = page_title(t, year)
            if title is None:
                continue
            text, url = fetch_page(title, session)
            if progress:
                progress(f"calendar: {title}: {'read' if text else 'no page'}")
            time.sleep(pause)
            if not text:
                missing.append(title)
                continue
            games = parse_games(text, year)
            if not games:
                missing.append(title)
                continue
            pages += 1
            for g in games:
                fresh.append({"id": f"G-{t['id']}-{g['date']}-{g['home_away'][0]}", "team_id": t["id"], "team": t["name"], **g,
                              "as_of_date": today, "source_url": url, "source_date": today, "label": "Reported",     # an encyclopedia, not the primary source
                              "note": "Game calendar from Wikipedia (CC BY-SA 4.0): date, opponent, arena and announced attendance. No scores or player statistics."})
    # a page that could not be read this time keeps the rows it had before
    got = {(r["team_id"], r["date"][:4]) for r in fresh}
    kept = [r for r in old if (r["team_id"], r["date"][:4]) not in got]
    rows = sorted({r["id"]: r for r in kept + fresh}.values(), key=lambda r: (r["date"], r["team_id"]))
    with out_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    return {"games": len(rows), "changed": len(rows) - len(old), "pages": pages, "missing": missing}


if __name__ == "__main__":
    print(update_games())
