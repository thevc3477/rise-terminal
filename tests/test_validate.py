import csv
import sqlite3

import pytest

from pathlib import Path

from rise import load as load_mod
from rise.tables import TABLES
from rise.validate import validate_row

KNOWN = {"teams": {"T1"}, "deals": {"D1"}}

EXAMPLES = Path(__file__).parent / "fixtures" / "example_data"


def deal(**over):
    row = {
        "id": "D9", "team_id": "T1", "league": "", "partner": "Brand", "industry": "finance", "category": "Retail",
        "deal_type": "Sponsorship", "value_usd": "", "start_date": "2026-01-01", "term": "",
        "as_of_date": "2026-01-01", "source_url": "https://example.org/a", "source_date": "2026-01-01",
        "label": "Reported", "note": "",
    }
    row.update(over)
    return row


def test_valid_row_passes():
    row, errs = validate_row(TABLES["deals"], deal(), KNOWN)
    assert errs == [] and row is not None


def test_missing_source_url_rejected():
    row, errs = validate_row(TABLES["deals"], deal(source_url=""), KNOWN)
    assert row is None and any("source_url" in e for e in errs)


def test_missing_label_rejected():
    row, errs = validate_row(TABLES["deals"], deal(label=""), KNOWN)
    assert row is None and any("label" in e for e in errs)


def test_bad_label_rejected():
    row, errs = validate_row(TABLES["deals"], deal(label="Gossip"), KNOWN)
    assert row is None


def test_blank_value_usd_stays_blank():
    row, errs = validate_row(TABLES["deals"], deal(value_usd=""), KNOWN)
    assert errs == [] and row["value_usd"] is None


def test_value_usd_parsed_with_commas():
    row, _ = validate_row(TABLES["deals"], deal(value_usd="$1,250,000"), KNOWN)
    assert row["value_usd"] == 1_250_000


def test_value_usd_words_rejected():
    row, errs = validate_row(TABLES["deals"], deal(value_usd="1.2B"), KNOWN)
    assert row is None


def test_unknown_team_rejected():
    row, errs = validate_row(TABLES["deals"], deal(team_id="NOPE"), KNOWN)
    assert row is None and any("not found" in e for e in errs)


def test_deal_needs_team_or_league():
    row, errs = validate_row(TABLES["deals"], deal(team_id="", league=""), KNOWN)
    assert row is None
    row, errs = validate_row(TABLES["deals"], deal(team_id="", league="WNBA"), KNOWN)
    assert row is not None


def test_bad_date_rejected():
    row, errs = validate_row(TABLES["deals"], deal(start_date="1/5/2026"), KNOWN)
    assert row is None


def test_example_row_must_say_example():
    row, errs = validate_row(TABLES["deals"], deal(id="EX-D9", note="fictional"), KNOWN)
    assert row is None
    row, errs = validate_row(TABLES["deals"], deal(id="EX-D9", note="EXAMPLE row"), KNOWN)
    assert row is not None


def test_valuation_outlet_enum():
    base = {"id": "V1", "team_id": "T1", "outlet": "ESPN", "year": "2025", "value_usd": "",
            "as_of_date": "", "source_url": "https://example.org/v", "source_date": "", "label": "Reported", "note": ""}
    row, errs = validate_row(TABLES["valuations"], base, KNOWN)
    assert row is None


def test_seed_csvs_load_cleanly(tmp_path, monkeypatch):
    """The shipped seed CSVs must load with zero rejections, and blank values stay NULL."""
    db = tmp_path / "t.db"
    monkeypatch.setattr(load_mod, "REJECTS_PATH", tmp_path / "rej.csv")
    report = load_mod.load_all(data_dir=EXAMPLES, db_path=db)
    assert report.ok, report.summary()
    with sqlite3.connect(db) as c:
        n_null = c.execute("SELECT COUNT(*) FROM deals WHERE value_usd IS NULL").fetchone()[0]
    assert n_null >= 1


def test_csv_with_bad_rows_is_rejected(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    for t in TABLES.values():
        with (data / f"{t.name}.csv").open("w", newline="") as f:
            csv.writer(f).writerow(t.all_columns)
    with (data / "teams.csv").open("a", newline="") as f:
        w = csv.writer(f)
        w.writerow(["T1", "Team", "City", "WNBA", "2000", "active", "", "", "", "", "Confirmed", ""])  # no source_url
    monkeypatch.setattr(load_mod, "REJECTS_PATH", tmp_path / "rej.csv")
    report = load_mod.load_all(data_dir=data, db_path=tmp_path / "t.db")
    assert report.loaded["teams"] == 0 and len(report.rejected) == 1
