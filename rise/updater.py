"""Install an update pack (a .zip made for RISE) from inside the app.

Safety rules:
- Only known project files are accepted (app code, schema, scripts, data CSVs, docs, theme).
- Paths that try to leave the project folder are refused.
- Every file that gets replaced is first copied to backups/<timestamp>/ so nothing is lost.
"""

from __future__ import annotations

import io
import re
import shutil
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
ALLOWED = [
    r"app\.py", r"schema\.sql", r"README\.md", r"requirements\.txt", r"pytest\.ini", r"Start RISE\.command",
    r"\.streamlit/config\.toml", r"rise/[A-Za-z0-9_]+\.py", r"scripts/[A-Za-z0-9_]+\.py",
    r"tests/[A-Za-z0-9_]+\.py", r"data/[A-Za-z0-9_]+\.csv",
]
_ALLOWED_RE = re.compile("^(" + "|".join(ALLOWED) + ")$")


def _strip_top_folder(names: list[str]) -> str:
    """If everything sits inside one top folder (e.g. 'rise_terminal/'), return that prefix."""
    tops = {n.split("/", 1)[0] for n in names if "/" in n}
    loose = [n for n in names if "/" not in n]
    if len(tops) == 1 and not loose:
        top = tops.pop()
        if top not in ("rise", "scripts", "tests", "data", ".streamlit"):
            return top + "/"
    return ""


def plan_update(zip_bytes: bytes) -> tuple[list[str], list[str]]:
    """Return (files that would be installed, entries that are refused)."""
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
        names = [n for n in z.namelist() if not n.endswith("/") and "__MACOSX" not in n and not n.endswith(".DS_Store")]
    prefix = _strip_top_folder(names)
    ok, refused = [], []
    for n in names:
        rel = n[len(prefix):] if prefix and n.startswith(prefix) else n
        p = PurePosixPath(rel)
        if p.is_absolute() or ".." in p.parts or not _ALLOWED_RE.match(rel):
            refused.append(n)
        else:
            ok.append(rel)
    return sorted(ok), sorted(refused)


def install_update(zip_bytes: bytes, root: Path = ROOT) -> dict:
    """Install the pack. Returns {'installed': [...], 'refused': [...], 'backup_dir': str | None}."""
    ok, refused = plan_update(zip_bytes)
    if not ok:
        return {"installed": [], "refused": refused, "backup_dir": None}
    backup = root / "backups" / datetime.now().strftime("%Y%m%d-%H%M%S")
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
        names = [n for n in z.namelist() if not n.endswith("/")]
        prefix = _strip_top_folder([n for n in names if "__MACOSX" not in n and not n.endswith(".DS_Store")])
        for rel in ok:
            target = root / rel
            if target.exists():
                (backup / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target, backup / rel)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(z.read(prefix + rel))
            if rel.endswith(".command"):
                target.chmod(0o755)
    return {"installed": ok, "refused": refused, "backup_dir": str(backup) if backup.exists() else None}
