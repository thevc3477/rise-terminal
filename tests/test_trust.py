import pandas as pd

from rise.trust import facts, summary

T = {"deals": pd.DataFrame([{"label": "Confirmed", "source_url": "https://pr.nba.com/a", "as_of_date": "2026-12-01"},
                            {"label": "Rumor", "source_url": "https://www.cbssports.com/b", "as_of_date": "2026-01-01"}]),
     "fan_interest": pd.DataFrame([{"label": "Confirmed", "source_url": "https://wikimedia.org/x", "as_of_date": "2026-12-01"}] * 50),
     "sources": pd.DataFrame([{"url": "https://x"}])}


def test_bulk_tables_do_not_swamp_the_researched_facts():
    s = summary(facts(T), today=pd.Timestamp("2026-12-02").date())
    assert s["facts"] == 2 and s["bulk_rows"] == 50
    assert {m["name"]: round(m["pct"]) for m in s["labels"]} == {"Confirmed": 50, "Rumor": 50}
    assert s["with_source"] == 2 and round(s["checked_90"]) == 50


def test_every_table_reports_when_it_was_last_checked():
    s = summary(facts(T), today=pd.Timestamp("2026-12-02").date())
    d = next(r for r in s["by_table"] if r["table"] == "deals")
    assert d["last_checked"] == "2026-12-01" and d["oldest_check"] == "2026-01-01" and d["Rumor"] == 1
