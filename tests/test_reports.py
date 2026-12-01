import sqlite3

import pandas as pd

from pathlib import Path

from rise import load as load_mod
from rise import reports
from rise.athlete_value import load_assumptions
from rise.tables import TABLES

EXAMPLES = Path(__file__).parent / "fixtures" / "example_data"


def _db(tmp_path, monkeypatch):
    monkeypatch.setattr(load_mod, "REJECTS_PATH", tmp_path / "rej.csv")
    load_mod.load_all(data_dir=EXAMPLES, db_path=tmp_path / "t.db")
    with sqlite3.connect(tmp_path / "t.db") as c:
        t = {n: pd.read_sql_query(f"SELECT * FROM {n}", c) for n in TABLES}
        vi = pd.read_sql_query("SELECT * FROM athlete_value_inputs", c)
    return t, vi


def test_three_briefs_render_one_page_with_footer(tmp_path, monkeypatch):
    t, vi = _db(tmp_path, monkeypatch)
    briefs = [reports.team_report("EX-T1", t), reports.athlete_report("EX-P1", t, load_assumptions(), vi),
              reports.city_report("Example City", t)]
    for b in briefs:
        md = reports.to_markdown(b)
        assert reports.FOOTER in md and "[source](" in md
        assert reports.to_pdf(b)[:4] == b"%PDF"


def test_athlete_brief_shows_range_and_missing_salary(tmp_path, monkeypatch):
    t, vi = _db(tmp_path, monkeypatch)
    md = reports.to_markdown(reports.athlete_report("EX-P1", t, load_assumptions(), vi))
    assert "Wide range" in md and "Core range" in md and "no reported salary on record" in md
    assert "not disclosed" in md      # undisclosed deal value stays undisclosed


def test_empty_city_says_nothing_on_record(tmp_path, monkeypatch):
    t, vi = _db(tmp_path, monkeypatch)
    assert reports.to_markdown(reports.city_report("Nowhere", t)).count("_Nothing on record._") == 5
