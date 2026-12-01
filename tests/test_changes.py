from datetime import date

import pandas as pd

from rise.changes import changed_since, watch_hits


def test_changed_since_uses_latest_date_and_skips_old_rows():
    t = {"deals": pd.DataFrame([
            {"id": "D1", "as_of_date": "2026-01-01", "source_date": "2026-06-01"},
            {"id": "D2", "as_of_date": "2025-01-01", "source_date": None}]),
         "teams": pd.DataFrame([{"id": "T1", "as_of_date": "2024-01-01", "source_date": None}])}
    c = changed_since(t, date(2026, 5, 1))
    assert list(c) == ["deals"] and list(c["deals"]["id"]) == ["D1"]
    assert changed_since(t, date(2030, 1, 1)) == {}


def test_watch_hits():
    n = pd.DataFrame([{"entity": "Team A", "headline": "x", "summary": None},
                      {"entity": None, "headline": "Owner B buys stake", "summary": None}])
    assert len(watch_hits(n, ["owner b"])) == 1 and watch_hits(n, []).empty
