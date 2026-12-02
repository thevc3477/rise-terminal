"""Daily backup of RISE's data to a private GitHub repository (never the public one).

What goes in:
  main branch  the data files (CSV), the model report and estimates, and the refresh log. Text, so every day's
               change is kept in the history and any past day's database can be rebuilt from it.
  db branch    one compressed copy of rise.db, replaced each day (only the latest is kept, so the backup stays small).

What never goes in: the contact email file, the X key, or anything else whose name marks it as private.

Set up once (see the README): a private repository cloned to ~/rise/backup and ~/rise/backup_db, using an SSH key
that can only write to that one repository.
"""

from __future__ import annotations

import gzip
import os
import shutil
import sqlite3
import subprocess
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOME_RISE = Path.home() / "rise"
BACKUP, BACKUP_DB = HOME_RISE / "backup", HOME_RISE / "backup_db"
KEY = Path.home() / ".ssh" / "rise_backup"
NEVER = ("contact", "key", "secret", "token", ".env")        # file names that must never be copied


def git(folder: Path, *args: str) -> str:
    env = dict(os.environ)
    if KEY.exists():
        env["GIT_SSH_COMMAND"] = f'ssh -i "{KEY}" -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new'
    out = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, env=env)
    if out.returncode != 0:
        raise RuntimeError(f"git {' '.join(args[:2])}: {(out.stderr or out.stdout).strip()[:300]}")
    return out.stdout.strip()


def copy_into(src: Path, dest_dir: Path) -> int:
    if not src.exists() or any(w in src.name.lower() for w in NEVER):
        return 0
    dest_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest_dir / src.name)
    return 1


def run() -> tuple[int, str]:
    if not (BACKUP / ".git").exists():
        return 0, "skipped: the backup folder is not set up yet"
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    n = 0
    for f in sorted((ROOT / "data").glob("*.csv")):
        if not f.name.startswith("_"):
            n += copy_into(f, BACKUP / "data")
    for name in ("pageviews_history.csv", "pageviews_history_sources.csv"):       # large, but it never changes after the first copy
        n += copy_into(HOME_RISE / "data" / name, BACKUP / "history")
    for name in ("fan_estimates.csv", "fan_model_report.json"):
        n += copy_into(HOME_RISE / "data" / name, BACKUP / "model")
    n += copy_into(HOME_RISE / "logs" / "refresh.csv", BACKUP / "logs")
    git(BACKUP, "add", "-A")
    changed = git(BACKUP, "status", "--porcelain")
    if changed:
        git(BACKUP, "-c", "user.name=RISE backup", "-c", "user.email=backup@rise.local", "commit", "-q", "-m", f"Backup {stamp}")
    git(BACKUP, "push", "-q", "origin", "HEAD:main")
    msg = f"{n} files checked, {len(changed.splitlines())} changed"

    db = HOME_RISE / "data" / "rise.db"
    if db.exists() and (BACKUP_DB / ".git").exists():
        tmp = BACKUP_DB / "rise.db.tmp"
        src, dst = sqlite3.connect(db), sqlite3.connect(tmp)
        with dst:
            src.backup(dst)                              # a consistent copy even if the app is reading the database
        src.close(); dst.close()
        with tmp.open("rb") as fi, gzip.open(BACKUP_DB / "rise.db.gz", "wb") as fo:
            shutil.copyfileobj(fi, fo)
        tmp.unlink()
        (BACKUP_DB / "README.txt").write_text(f"rise.db as of {stamp}. Only the latest copy is kept here.\n")
        # one fresh commit with no history, so the repository holds a single copy of the database
        git(BACKUP_DB, "checkout", "-q", "--orphan", "fresh")
        git(BACKUP_DB, "add", "-A")
        git(BACKUP_DB, "-c", "user.name=RISE backup", "-c", "user.email=backup@rise.local", "commit", "-q", "-m", f"rise.db {stamp}")
        git(BACKUP_DB, "branch", "-M", "db")
        git(BACKUP_DB, "push", "-q", "--force", "origin", "db")
        msg += f"; database copy {(BACKUP_DB / 'rise.db.gz').stat().st_size / 1e6:.1f} MB"
    return len(changed.splitlines()), msg


if __name__ == "__main__":
    print(run())
