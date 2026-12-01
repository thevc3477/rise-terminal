"""Optional: pull recent posts from VERIFIED X (Twitter) accounts through X's official API.

NOT TESTED: this needs a paid X API key, which RISE does not have. It is written against X API v2
(users/by and users/:id/tweets) and switches on only when the RISE_X_BEARER_TOKEN environment
variable is set. RISE never scrapes x.com.

Accounts to follow go in data/x_accounts.csv (one handle per row, without the @).
Only accounts X reports as verified are used. Each post is saved as a news item with a link to the post.
"""

from __future__ import annotations

import csv
import os
from pathlib import Path

import requests

from .news import NEWS_CSV, build_matcher, categorize
from .tables import TABLES
from .validate import validate_row

ROOT = Path(__file__).resolve().parent.parent
ACCOUNTS_CSV = ROOT / "data" / "x_accounts.csv"
API = "https://api.x.com/2"


KEY_FILE = ROOT / ".rise_x_key"      # stays on this computer; never part of an update or a report


def token() -> str | None:
    """The X API key: from the RISE_X_BEARER_TOKEN environment variable, or saved from the News page."""
    env = os.environ.get("RISE_X_BEARER_TOKEN")
    if env:
        return env
    try:
        return KEY_FILE.read_text().strip() or None
    except Exception:  # noqa: BLE001
        return None


def save_token(value: str) -> None:
    KEY_FILE.write_text(value.strip())
    try:
        KEY_FILE.chmod(0o600)
    except Exception:  # noqa: BLE001
        pass


def forget_token() -> None:
    try:
        KEY_FILE.unlink()
    except Exception:  # noqa: BLE001
        pass


def load_accounts(path: Path = ACCOUNTS_CSV) -> list[str]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8-sig") as f:
        return [r["handle"].strip().lstrip("@") for r in csv.DictReader(f) if (r.get("handle") or "").strip()]


def fetch_x_posts(team_names: list[str], athlete_names: list[str], per_account: int = 10,
                  news_path: Path = NEWS_CSV) -> dict:
    """Append recent posts from verified accounts to news_items.csv. Returns {'added', 'skipped_unverified', 'errors'}."""
    tok = token()
    if not tok:
        return {"added": 0, "skipped_unverified": [], "errors": ["No X API key set (RISE_X_BEARER_TOKEN)."]}
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {tok}", "User-Agent": "RISE-prototype/0.1"})
    _, find_entity = build_matcher(team_names, athlete_names)
    table = TABLES["news_items"]
    existing = list(csv.DictReader(news_path.open(newline="", encoding="utf-8-sig"))) if news_path.exists() else []
    known = {r["source_url"] for r in existing}
    out = {"added": 0, "skipped_unverified": [], "errors": []}
    new_rows = []
    for handle in load_accounts():
        try:
            u = s.get(f"{API}/users/by/username/{handle}", params={"user.fields": "verified,verified_type,name"}, timeout=20)
            u.raise_for_status()
            user = u.json().get("data") or {}
            if not user.get("verified"):
                out["skipped_unverified"].append(handle)
                continue
            t = s.get(f"{API}/users/{user['id']}/tweets",
                      params={"max_results": max(5, min(per_account, 100)), "tweet.fields": "created_at",
                              "exclude": "retweets,replies"}, timeout=20)
            t.raise_for_status()
            for post in t.json().get("data") or []:
                url = f"https://x.com/{handle}/status/{post['id']}"
                if url in known:
                    continue
                text = " ".join((post.get("text") or "").split())[:280]
                day = (post.get("created_at") or "")[:10]
                etype, entity = find_entity(text)
                row = {"id": f"N-X{post['id']}", "date": day, "headline": f"@{handle}: {text}", "category": categorize(text),
                       "entity_type": etype, "entity": entity, "summary": "", "as_of_date": day, "source_url": url,
                       "source_date": day, "label": "Reported",
                       "note": f"Post by verified X account @{handle} ({user.get('name', '')}), via the X API."}
                clean, errs = validate_row(table, row, {})
                if not errs:
                    known.add(url)
                    new_rows.append(row)
        except Exception as e:  # noqa: BLE001
            out["errors"].append(f"@{handle}: {str(e)[:100]}")
    if new_rows:
        with news_path.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=table.all_columns, extrasaction="ignore")
            w.writeheader()
            for r in existing + new_rows:
                w.writerow({c: r.get(c, "") for c in table.all_columns})
    out["added"] = len(new_rows)
    return out
