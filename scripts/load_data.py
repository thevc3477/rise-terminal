"""Rebuild rise.db from the CSV files in /data.

Usage:
  python scripts/load_data.py                    # load everything (EXAMPLE rows included)
  python scripts/load_data.py --exclude-examples # skip rows whose id starts with EX-
  python scripts/load_data.py --strict           # exit with an error if any row is rejected
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rise.load import load_all  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--exclude-examples", action="store_true", help="skip EXAMPLE rows (id starts with EX-)")
    ap.add_argument("--strict", action="store_true", help="exit 1 if any row or file is rejected")
    args = ap.parse_args()

    report = load_all(include_examples=not args.exclude_examples)
    print(report.summary())
    if args.strict and not report.ok:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
