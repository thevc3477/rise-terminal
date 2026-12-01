"""Optional: look up SEC EDGAR filings (e.g. Form D private raises) for a company.

This is a LOOKUP helper for manual research. It never writes to the database. Review the
results, then add anything relevant to data/deals.csv or data/sources.csv by hand.

SEC rules followed (https://www.sec.gov/os/accessing-edgar-data):
- A User-Agent with your name/company and email is REQUIRED. Pass --user-agent
  (or set RISE_SEC_USER_AGENT), e.g. "RISE Research research@yourdomain.com".
- Max 10 requests per second; this script stays below that.

Usage:
  python scripts/sec_edgar_lookup.py --company "Example Holdings" --user-agent "RISE Research you@yourdomain.com"   # full-text search
  python scripts/sec_edgar_lookup.py --cik 0001234567 --forms D,D/A
  python scripts/sec_edgar_lookup.py --cik 0001234567 --csv data/_sec_candidates.csv
"""

from __future__ import annotations

import argparse
import csv
import os
import sys
import time

import requests

MIN_INTERVAL = 0.15  # seconds between requests (about 6-7/sec, under the SEC's 10/sec limit)
MAX_RETRIES = 4
FTS = "https://efts.sec.gov/LATEST/search-index"  # EDGAR full-text search (used by sec.gov's search page)


class EdgarClient:
    def __init__(self, user_agent: str):
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": user_agent, "Accept-Encoding": "gzip, deflate"})
        self._last = 0.0

    def get(self, url: str, **params) -> requests.Response:
        for attempt in range(MAX_RETRIES):
            wait = MIN_INTERVAL - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            r = self.s.get(url, params=params or None, timeout=30)
            self._last = time.monotonic()
            if r.status_code in (429, 503) and attempt < MAX_RETRIES - 1:
                backoff = 2 ** (attempt + 1)
                print(f"  SEC returned {r.status_code}, retrying in {backoff}s")
                time.sleep(backoff)
                continue
            r.raise_for_status()
            return r
        raise RuntimeError("unreachable")

    def search(self, query: str, forms: set[str]) -> list[dict]:
        """EDGAR full-text search: filings that mention the exact phrase (2001 onward)."""
        params = {"q": f'"{query}"'}
        if forms:
            params["forms"] = ",".join(sorted(forms))
        hits = self.get(FTS, **params).json().get("hits", {}).get("hits", [])
        rows = []
        for h in hits:
            src = h.get("_source", {})
            ciks = src.get("ciks") or [""]
            names = src.get("display_names") or [""]
            adsh = src.get("adsh", "")
            doc = h.get("_id", "").split(":", 1)[-1]
            cik = ciks[0]
            base = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{adsh.replace('-', '')}/" if cik and adsh else ""
            rows.append({
                "company": names[0], "cik": cik, "form": src.get("form") or src.get("file_type"),
                "filing_date": src.get("file_date"), "accession": adsh,
                "filing_url": base + doc if base else "", "index_url": base,
            })
        return rows

    def filings(self, cik: str, forms: set[str]) -> list[dict]:
        cik10 = str(int(cik)).zfill(10)
        data = self.get(f"https://data.sec.gov/submissions/CIK{cik10}.json").json()
        recent = data.get("filings", {}).get("recent", {})
        rows = []
        for form, fdate, acc, doc in zip(recent.get("form", []), recent.get("filingDate", []),
                                         recent.get("accessionNumber", []), recent.get("primaryDocument", [])):
            if forms and form not in forms:
                continue
            acc_nodash = acc.replace("-", "")
            rows.append({
                "company": data.get("name"), "cik": cik10, "form": form, "filing_date": fdate,
                "accession": acc,
                "filing_url": f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc_nodash}/{doc}",
                "index_url": f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc_nodash}/",
            })
        return rows


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--company", help="company name to search")
    g.add_argument("--cik", help="SEC CIK number")
    ap.add_argument("--forms", default="D,D/A", help="comma-separated form types (default: D,D/A)")
    ap.add_argument("--user-agent", default=os.environ.get("RISE_SEC_USER_AGENT"),
                    help='required by the SEC, e.g. "RISE Research you@yourdomain.com"; or set RISE_SEC_USER_AGENT')
    ap.add_argument("--csv", help="optional path to save filing results for manual review")
    args = ap.parse_args()

    if not args.user_agent or "@" not in args.user_agent:
        ap.error('--user-agent with a name and email is required by the SEC, e.g. "RISE Research you@yourdomain.com"')

    client = EdgarClient(args.user_agent)
    forms = {f.strip() for f in args.forms.split(",") if f.strip()}

    rows = client.search(args.company, forms) if args.company else client.filings(args.cik, forms)
    if not rows:
        print("No matching filings in the recent filings list.")
        return 0
    for r in rows:
        print(f"{r['filing_date']}  {r['form']:<6} {r['company']}  {r['filing_url']}")
    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
        print(f"\nSaved {len(rows)} rows to {args.csv} for manual review (not loaded into the database).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
