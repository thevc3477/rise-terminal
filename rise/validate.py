"""Row validation. A row that fails any rule is REJECTED (never silently fixed).

Hard rules:
- Every data row needs a source_url and a label (Confirmed / Reported / ESTIMATE).
- A blank value_usd stays blank (NULL). We never fill, guess or default it.
"""

from __future__ import annotations

import re
from datetime import date
from urllib.parse import urlparse

from .tables import LABELS, Table, is_example
from .sources import is_excluded

ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE = re.compile(r"(?:\+?\d[\s().-]*){10,}")  # 10+ digits with common separators


def _blank(v) -> bool:
    return v is None or (isinstance(v, str) and v.strip() == "")


def _valid_url(v: str) -> bool:
    p = urlparse(v.strip())
    return p.scheme in ("http", "https") and bool(p.netloc)


def _valid_date(v: str) -> bool:
    if not ISO_DATE.match(v.strip()):
        return False
    try:
        date.fromisoformat(v.strip())
        return True
    except ValueError:
        return False


def _parse_number(v: str) -> float:
    # Allow "1,250,000" or "$1,250,000" in spreadsheets; reject words like "1.2B".
    cleaned = v.strip().replace(",", "").replace("$", "")
    return float(cleaned)


def validate_row(table: Table, raw: dict, known_ids: dict[str, set[str]]) -> tuple[dict | None, list[str]]:
    """Return (clean_row, errors). clean_row is None if the row is rejected."""
    errors: list[str] = []
    row = {k: (raw.get(k).strip() if isinstance(raw.get(k), str) else raw.get(k)) for k in table.all_columns}
    for k, v in list(row.items()):
        if _blank(v):
            row[k] = None

    if row["id"] is None:
        errors.append("missing id")

    # --- Source + label rules (all data tables) ---
    if table.has_common:
        if row["source_url"] is None:
            errors.append("missing source_url")
        elif not _valid_url(row["source_url"]):
            errors.append(f"source_url is not a valid http(s) link: {row['source_url']!r}")
        elif is_excluded(row["source_url"]):
            errors.append("source_url is wnba.com or a team website, which RISE does not use as a source")
        if row["label"] is None:
            errors.append("missing label")
        elif row["label"] not in LABELS:
            errors.append(f"label must be one of {LABELS}, got {row['label']!r}")
        for dcol in ("as_of_date", "source_date"):
            if row[dcol] is not None and not _valid_date(row[dcol]):
                errors.append(f"{dcol} must be YYYY-MM-DD, got {row[dcol]!r}")
    else:  # sources registry
        if row.get("url") is not None and not _valid_url(row["url"]):
            errors.append(f"url is not a valid http(s) link: {row['url']!r}")

    # --- Required value fields ---
    for col in table.required:
        if row[col] is None:
            errors.append(f"missing required field {col}")

    # --- deals: team_id or league ---
    if table.name == "deals" and row["team_id"] is None and row["league"] is None:
        errors.append("deals need team_id or league")

    # --- planner tables: as_of_date required; public info only ---
    if table.require_as_of and row.get("as_of_date") is None:
        errors.append("missing as_of_date")
    if table.public_info_only:
        for col in table.all_columns:
            v = row.get(col)
            if not isinstance(v, str) or col == "source_url" or col in table.numeric or col in table.integer:
                continue                      # a dollar figure such as 4000000000 is not a phone number
            is_link = col in ("contact_url", "image_url", "profile_url")   # links may contain long digit ids, so only check them for emails
            if EMAIL.search(v) or (not is_link and PHONE.search(v)):
                errors.append(f"{col} looks like it contains an email or phone number; only public websites are allowed")
        cu = row.get("contact_url")
        if cu is not None and (not _valid_url(cu) or cu.lower().startswith(("mailto:", "tel:"))):
            errors.append("contact_url must be a public website link (http/https), not an email or phone")

    # --- athletes: salary only from a Reported source ---
    if table.name == "athletes" and row["salary_usd"] is not None and row["label"] != "Reported":
        errors.append("salary_usd may only be filled from a Reported source (set label to Reported, "
                      "or leave salary_usd blank)")

    # --- industry is case-insensitive in the CSV, stored lowercase ---
    if "industry" in table.enums and row.get("industry") is not None:
        row["industry"] = row["industry"].lower()

    # --- Enums ---
    for col, allowed in table.enums.items():
        if row[col] is not None and row[col] not in allowed:
            errors.append(f"{col} must be one of {allowed}, got {row[col]!r}")

    # --- Numbers: parse if present; NEVER fill a blank ---
    for col in table.numeric:
        if row[col] is not None:
            try:
                row[col] = _parse_number(row[col])
            except ValueError:
                errors.append(f"{col} must be a plain number (e.g. 250000000), got {row[col]!r}")
    for col in table.integer:
        if row[col] is not None:
            try:
                f = _parse_number(row[col])
                if f != int(f):
                    raise ValueError
                row[col] = int(f)
            except ValueError:
                errors.append(f"{col} must be a whole number, got {row[col]!r}")

    # --- Dates ---
    for col in table.dates:
        if row[col] is not None and not _valid_date(row[col]):
            errors.append(f"{col} must be YYYY-MM-DD, got {row[col]!r}")

    # --- Foreign keys ---
    for col, ref in table.foreign_keys.items():
        if row[col] is not None and row[col] not in known_ids.get(ref, set()):
            errors.append(f"{col}={row[col]!r} not found in {ref}")

    # --- EXAMPLE rows must say so in the note, to avoid confusion with real data ---
    if table.has_common and is_example(row["id"]):
        note = (row.get("note") or "")
        if "EXAMPLE" not in note.upper():
            errors.append("EXAMPLE rows (id starts with EX-) must include 'EXAMPLE' in the note")

    if errors:
        return None, errors
    return row, []
