"""The new database must accept every label the app accepts, and refuse nothing in the real data."""
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "model"))
import build_db  # noqa: E402

from rise.tables import LABELS  # noqa: E402


def test_rumor_rows_with_a_source_link_reach_the_database(tmp_path):
    db = tmp_path / "rise.db"
    out = build_db.build(db)
    assert out["refused"] == []                                   # nothing in the real data is thrown away
    con = sqlite3.connect(db)
    rumors = con.execute("""SELECT t.id, s.url FROM transactions t JOIN sources s ON s.id = t.source_id
                            WHERE t.confidence = 'Rumor'""").fetchall()
    assert {r[0] for r in rumors} >= {"TX-LAS-2026-1", "TX-LAS-2026-2"}
    assert all(url.startswith("http") for _, url in rumors)       # each one still links to its source
    labels = {r[0] for r in con.execute("SELECT DISTINCT confidence FROM transactions")}
    assert labels <= set(LABELS)


def test_builder_uses_the_shared_label_list():
    assert "Rumor" in LABELS and build_db.LABELS is LABELS
