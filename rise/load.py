"""Load the CSVs in /data into SQLite, rejecting any row that breaks the rules.

The CSV files are the source of truth. Every load rebuilds the database from scratch,
so editing a CSV (e.g. in Google Sheets, then re-exporting) is all it takes to update.
"""

from __future__ import annotations

import csv
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from .tables import TABLES, Table, load_order
from .validate import validate_row

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
DB_PATH = ROOT / "rise.db"
SCHEMA_PATH = ROOT / "schema.sql"
REJECTS_PATH = DATA_DIR / "_rejected_rows.csv"


@dataclass
class LoadReport:
    loaded: dict[str, int] = field(default_factory=dict)
    rejected: list[dict] = field(default_factory=list)   # {table, row_number, id, errors}
    file_errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.rejected and not self.file_errors

    def summary(self) -> str:
        lines = ["Loaded rows:"]
        for t, n in self.loaded.items():
            lines.append(f"  {t:<20} {n}")
        if self.file_errors:
            lines.append("\nFILE ERRORS:")
            lines += [f"  - {e}" for e in self.file_errors]
        if self.rejected:
            lines.append(f"\nREJECTED ROWS ({len(self.rejected)}), see {REJECTS_PATH.name}:")
            for r in self.rejected:
                lines.append(f"  - {r['table']} row {r['row_number']} (id={r['id']}): {r['errors']}")
        else:
            lines.append("\nNo rejected rows.")
        return "\n".join(lines)


def _read_csv(table: Table, data_dir: Path, report: LoadReport) -> list[tuple[int, dict]]:
    path = data_dir / f"{table.name}.csv"
    if not path.exists():
        return []      # a table added in a newer version: simply empty until its file arrives
    with path.open(newline="", encoding="utf-8-sig") as f:  # utf-8-sig handles Google Sheets/Excel BOM
        reader = csv.DictReader(f)
        header = [h.strip() for h in (reader.fieldnames or [])]
        # a file saved by an older version may lack newer optional columns: those are read as blank
        optional = [c for c in table.columns if c not in table.required]
        missing = [c for c in table.all_columns if c not in header and c not in optional]
        extra = [c for c in header if c not in table.all_columns]
        if missing or extra:
            report.file_errors.append(
                f"{path.name}: header mismatch (missing={missing}, unexpected={extra}). "
                f"Expected: {','.join(table.all_columns)}"
            )
            return []
        rows = []
        for i, raw in enumerate(reader, start=2):  # row 1 is the header
            raw = {(k or "").strip(): v for k, v in raw.items()}
            if all((v or "").strip() == "" for v in raw.values()):
                continue  # skip fully blank lines
            rows.append((i, raw))
        return rows


def missing_from_db(db_path: Path = DB_PATH) -> list[str]:
    """Tables or columns the code expects that this database file does not have (empty list = complete)."""
    if not Path(db_path).exists():
        return ["the database file"]
    gaps = []
    with sqlite3.connect(db_path) as conn:
        for name, table in TABLES.items():
            cols = {r[1] for r in conn.execute(f"PRAGMA table_info({name})")}
            if not cols:
                gaps.append(name)
            else:
                gaps += [f"{name}.{c}" for c in table.all_columns if c not in cols]
    return gaps


def db_is_stale(data_dir: Path = DATA_DIR, db_path: Path = DB_PATH) -> bool:
    """True when the app's database must be rebuilt: it is missing, lacks a table or column the code expects,
    or a data file or the schema has changed since it was built."""
    db_path = Path(db_path)
    if missing_from_db(db_path):
        return True
    built = db_path.stat().st_mtime
    newest = SCHEMA_PATH.stat().st_mtime
    for name in TABLES:
        f = Path(data_dir) / f"{name}.csv"
        if f.exists():
            newest = max(newest, f.stat().st_mtime)
    return newest > built


def load_all(data_dir: Path = DATA_DIR, db_path: Path = DB_PATH, include_examples: bool = True) -> LoadReport:
    report = LoadReport()
    known_ids: dict[str, set[str]] = {}
    clean: dict[str, list[dict]] = {}

    for table in load_order():
        seen: set[str] = set()
        clean[table.name] = []
        for row_number, raw in _read_csv(table, data_dir, report):
            row, errors = validate_row(table, raw, known_ids)
            if row and row["id"] in seen:
                row, errors = None, [f"duplicate id {row['id']!r}"]
            if row and not include_examples and str(row["id"]).upper().startswith("EX-"):
                continue
            if row is None:
                report.rejected.append(
                    {"table": table.name, "row_number": row_number, "id": raw.get("id"), "errors": "; ".join(errors)}
                )
                continue
            seen.add(row["id"])
            clean[table.name].append(row)
        known_ids[table.name] = seen

    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(SCHEMA_PATH.read_text())
        for table in load_order():
            cols = table.all_columns
            sql = f"INSERT INTO {table.name} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})"
            conn.executemany(sql, [[r[c] for c in cols] for r in clean[table.name]])
            report.loaded[table.name] = len(clean[table.name])
        conn.commit()
    finally:
        conn.close()

    with REJECTS_PATH.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["table", "row_number", "id", "errors"])
        w.writeheader()
        w.writerows(report.rejected)
    return report
