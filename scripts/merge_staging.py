"""Check researched rows and add the good ones to a data table. Rows that break a rule are refused and listed.

    python3 scripts/merge_staging.py <table> <staging csv>
"""
import csv
import sys
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from rise.tables import TABLES              # noqa: E402
from rise.validate import validate_row      # noqa: E402


def read(path):
    if not Path(path).exists():
        return []
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def merge(table_name: str, staging: str, keep=lambda r: True) -> tuple:
    table = TABLES[table_name]
    out_path = ROOT / "data" / f"{table_name}.csv"
    have = {r["id"]: r for r in read(out_path)}
    known = {n: {r["id"] for r in read(ROOT / "data" / f"{n}.csv")} for n in TABLES}
    sources = read(ROOT / "data" / "sources.csv")
    src_urls = {r["url"] for r in sources}
    next_id = max([int(r["id"].split("-")[1]) for r in sources] + [0]) + 1
    added, refused = 0, []
    for r in read(staging):
        if not keep(r):
            continue
        row = {c: (r.get(c) or "").strip() for c in table.all_columns}
        clean, errs = validate_row(table, row, known)
        if errs:
            refused.append((r.get("id"), "; ".join(errs)))
            continue
        added += row["id"] not in have
        have[row["id"]] = row
        if row["source_url"] not in src_urls:
            sources.append({"id": f"S-{next_id:04d}", "url": row["source_url"], "publisher": urlparse(row["source_url"]).netloc.replace("www.", ""),
                            "date": row["source_date"], "type": "news", "note": ""})
            src_urls.add(row["source_url"])
            next_id += 1
    with out_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=table.all_columns)
        w.writeheader()
        w.writerows(sorted(have.values(), key=lambda x: x["id"]))
    with (ROOT / "data" / "sources.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(sources[0]))
        w.writeheader()
        w.writerows(sources)
    return added, refused


if __name__ == "__main__":
    a, bad = merge(sys.argv[1], sys.argv[2])
    print(f"added {a}; refused {len(bad)}")
    for b in bad:
        print("  refused", b)
