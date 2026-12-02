"""Refresh RISE from the sources that allow automatic collection, then rebuild the database.

    python3 scripts/refresh.py            run every job
    python3 scripts/refresh.py news       run one job (news, pageviews, database, estimates or backup)

Each run adds one line per job to ~/rise/logs/refresh.csv: time, job, ok or FAILED, rows changed, message.
A job that fails is logged and the others still run. Nothing here needs a password or a paid key.
"""

from __future__ import annotations

import csv
import sys
import traceback
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
LOG_DIR = Path.home() / "rise" / "logs"
LOG = LOG_DIR / "refresh.csv"


def count(name: str) -> int:
    path = ROOT / "data" / f"{name}.csv"
    with path.open(newline="", encoding="utf-8-sig") as f:
        return max(0, sum(1 for _ in csv.reader(f)) - 1)


def job_news() -> tuple[int, str]:
    """Official feeds only (the ones switched on in data/news_feeds.csv). robots.txt is checked before each pull."""
    import pandas as pd
    from rise.news import MIN_HOURS_BETWEEN_PULLS, fetch_news, is_stale, mark_fetched

    if not is_stale(MIN_HOURS_BETWEEN_PULLS):
        return 0, f"skipped: the feeds were checked less than {MIN_HOURS_BETWEEN_PULLS} hours ago"

    teams = pd.read_csv(ROOT / "data" / "teams.csv")["name"].tolist()
    athletes = pd.read_csv(ROOT / "data" / "athletes.csv")["name"].tolist()
    rep = fetch_news(teams, athletes)
    mark_fetched()
    failed = [f"{e['feed']}: {e['error']}" for e in rep.per_feed if e["error"]]
    msg = f"{len(rep.per_feed) - len(failed)} of {len(rep.per_feed)} feeds read"
    if failed:
        msg += "; problems: " + " | ".join(failed)
    if rep.per_feed and len(failed) == len(rep.per_feed):
        raise RuntimeError(msg)
    return rep.added, msg


def job_pageviews() -> tuple[int, str]:
    """Daily Wikipedia page views (Wikimedia's public API, which allows automated use with a named client)."""
    from rise.pageviews import latest_day, update_pageviews

    last = latest_day()
    end = date.today() - timedelta(days=1)
    start = (last + timedelta(days=1)) if last else end - timedelta(days=30)
    if start > end:
        return 0, "already up to date"
    out = update_pageviews(start, end)
    return out["added"] + out["updated"], f"{start} to {end}, {out['articles']} pages" + (f", {len(out['missing'])} missing" if out["missing"] else "")


def job_schedule() -> tuple[int, str]:
    """Game dates from Wikipedia's team season pages (official API). Checked once a week: schedules rarely change."""
    from rise.schedule import GAMES_CSV, update_games

    if GAMES_CSV.exists() and date.today().weekday() != 0:
        return 0, "skipped: the game calendar is checked on Mondays"
    out = update_games()
    return abs(out["changed"]), f"{out['games']} games from {out['pages']} season pages" + (f"; {len(out['missing'])} pages not published yet" if out["missing"] else "")


def job_database() -> tuple[int, str]:
    """Rebuild ~/rise/data/rise.db from the CSVs. Rows without a source link are refused, never loaded."""
    sys.path.insert(0, str(ROOT / "model"))
    import build_db

    out = build_db.build(build_db.DEFAULT_DB)
    counts = out.get("counts", {}) if isinstance(out, dict) else {}
    refused = out.get("refused", []) if isinstance(out, dict) else []
    # the app keeps its own working copy (rise.db beside the code): rebuild that too, so the two never drift apart
    from rise.load import load_all, missing_from_db

    rep = load_all()
    gaps = missing_from_db()
    if gaps:
        raise RuntimeError("the app's database is missing: " + ", ".join(gaps[:8]))
    return sum(counts.values()), (f"{len(counts)} tables, {len(refused)} row(s) refused; "
                                  f"app copy rebuilt, {len(rep.rejected)} row(s) rejected")


def job_estimates() -> tuple[int, str]:
    """Re-score the saved fan interest model on the newest data. Every output is labeled ESTIMATE."""
    sys.path.insert(0, str(ROOT / "model"))
    import fan_model

    if not fan_model.MODEL_FILE.exists():
        return 0, "skipped: no saved model yet (run: python model/fan_model.py train)"
    df = fan_model.score()
    return len(df), f"estimates for the 7 days after {df['data_through'].iloc[0]}" if len(df) else "no page had 28 complete days"


def job_backup() -> tuple[int, str]:
    """Copy the data files and the database to the private backup repository. Runs last."""
    import backup

    return backup.run()


JOBS = {"news": job_news, "pageviews": job_pageviews, "schedule": job_schedule, "database": job_database, "estimates": job_estimates, "backup": job_backup}


def main(which: list[str]) -> int:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    new_file = not LOG.exists()
    bad = 0
    with LOG.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(["time", "job", "result", "rows_changed", "message"])
        for name in which:
            started = datetime.now().isoformat(timespec="seconds")
            try:
                changed, msg = JOBS[name]()
                w.writerow([started, name, "ok", changed, msg])
                print(f"{started}  {name:10} ok      {changed:>7} row(s)  {msg}")
            except Exception as e:  # noqa: BLE001
                bad += 1
                w.writerow([started, name, "FAILED", 0, f"{type(e).__name__}: {e}"[:400]])
                print(f"{started}  {name:10} FAILED  {type(e).__name__}: {e}")
                traceback.print_exc()
            f.flush()
    return 1 if bad else 0


if __name__ == "__main__":
    picked = [a for a in sys.argv[1:] if a in JOBS] or list(JOBS)
    sys.exit(main(picked))
