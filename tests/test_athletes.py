import sqlite3

import pandas as pd

from pathlib import Path

from rise import load as load_mod
from rise.athlete_value import Assumption, estimate_table, method_ranges
from rise.tables import TABLES
from rise.validate import validate_row

KNOWN = {"teams": {"T1"}, "athletes": {"P1"}}

EXAMPLES = Path(__file__).parent / "fixtures" / "example_data"


def athlete(**over):
    row = {"id": "P9", "name": "Player", "team_id": "T1", "position": "Guard", "salary_usd": "",
           "social_followers": "1000", "as_of_date": "2026-01-01", "source_url": "https://example.org/p",
           "source_date": "", "label": "Confirmed", "note": ""}
    row.update(over)
    return row


def athlete_deal(**over):
    row = {"id": "AD9", "athlete_id": "P1", "brand": "Brand", "industry": "beauty", "deal_type": "Endorsement",
           "value_usd": "", "start_date": "", "as_of_date": "", "source_url": "https://example.org/d",
           "source_date": "", "label": "Reported", "note": ""}
    row.update(over)
    return row


def test_salary_requires_reported_label():
    row, errs = validate_row(TABLES["athletes"], athlete(salary_usd="80000", label="Confirmed"), KNOWN)
    assert row is None and any("Reported" in e for e in errs)
    row, errs = validate_row(TABLES["athletes"], athlete(salary_usd="80000", label="Reported"), KNOWN)
    assert row is not None and row["salary_usd"] == 80000


def test_blank_salary_ok_with_any_label():
    row, errs = validate_row(TABLES["athletes"], athlete(salary_usd="", label="Confirmed"), KNOWN)
    assert row is not None and row["salary_usd"] is None


def test_industry_enum_and_case():
    row, errs = validate_row(TABLES["athlete_deals"], athlete_deal(industry="Food & Beverage"), KNOWN)
    assert row is not None and row["industry"] == "food & beverage"
    row, errs = validate_row(TABLES["athlete_deals"], athlete_deal(industry="crypto"), KNOWN)
    assert row is None


def test_athlete_deal_blank_value_stays_blank():
    row, errs = validate_row(TABLES["athlete_deals"], athlete_deal(value_usd=""), KNOWN)
    assert row["value_usd"] is None


A = {
    "usd_per_follower": Assumption("usd_per_follower", 0.02, 0.10, "", True, ""),
    "usd_per_pageview": Assumption("usd_per_pageview", 1.0, 2.0, "", True, ""),
    "usd_per_undisclosed_deal": Assumption("usd_per_undisclosed_deal", 5000, 50000, "", True, ""),
}


def test_methods_skip_missing_inputs():
    m = method_ranges({"deal_count": 0, "social_followers": None, "avg_daily_pageviews": None}, A)
    assert m == {}


def test_deals_method_uses_disclosed_plus_undisclosed_range():
    m = method_ranges({"deal_count": 3, "disclosed_deal_count": 1, "disclosed_deal_total_usd": 100000}, A)
    low, high, placeholder = m["deals"]
    assert low == 100000 + 2 * 5000 and high == 100000 + 2 * 50000 and placeholder


def test_all_disclosed_deals_need_no_assumption():
    m = method_ranges({"deal_count": 1, "disclosed_deal_count": 1, "disclosed_deal_total_usd": 100000}, A)
    assert m["deals"] == (100000, 100000, False)


def test_estimate_is_always_a_range_never_single_number():
    df = pd.DataFrame([{"athlete_id": "P1", "athlete": "A", "deal_count": 1, "disclosed_deal_count": 0,
                        "disclosed_deal_total_usd": None, "social_followers": 100000, "avg_daily_pageviews": 500,
                        "pageview_days": 3, "cited_value_count": 1, "cited_value_min_usd": 300000,
                        "cited_value_max_usd": 300000}])
    est = estimate_table(df, A)
    r = est.iloc[0]
    assert r["label"] == "ESTIMATE" and r["methods_used"] == 4
    assert r["wide_low"] <= r["core_low"] <= r["core_high"] <= r["wide_high"]
    banned = {"value", "estimate", "true_value", "worth", "point_estimate", "mid"}
    assert not banned & set(est.columns)


def test_view_and_seed_data_load(tmp_path, monkeypatch):
    db = tmp_path / "t.db"
    monkeypatch.setattr(load_mod, "REJECTS_PATH", tmp_path / "rej.csv")
    report = load_mod.load_all(data_dir=EXAMPLES, db_path=db)
    assert report.ok, report.summary()
    with sqlite3.connect(db) as c:
        rows = c.execute("SELECT athlete_id, deal_count, disclosed_deal_count FROM athlete_value_inputs").fetchall()
    assert rows
