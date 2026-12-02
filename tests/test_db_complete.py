"""The app's own database must hold every table and column the code expects, and notice when it does not."""
import os
import sqlite3
import time

from rise.load import DATA_DIR, db_is_stale, load_all, missing_from_db
from rise.tables import TABLES


def test_app_database_has_every_table_and_column(tmp_path):
    db = tmp_path / "rise.db"
    rep = load_all(db_path=db)
    assert missing_from_db(db) == []
    assert rep.rejected == []                              # nothing in the real data is rejected
    with sqlite3.connect(db) as conn:
        have = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert set(TABLES) <= have


def test_a_database_from_an_older_version_is_rebuilt(tmp_path):
    db = tmp_path / "rise.db"
    assert db_is_stale(db_path=db)                         # no file yet
    load_all(db_path=db)
    assert not db_is_stale(db_path=db)
    with sqlite3.connect(db) as conn:                      # what an old install looks like: a newer table is not there
        conn.execute("DROP TABLE transactions")
    assert "transactions" in missing_from_db(db) and db_is_stale(db_path=db)


def test_a_newer_data_file_makes_it_stale(tmp_path):
    db = tmp_path / "rise.db"
    load_all(db_path=db)
    old = time.time() - 3600
    os.utime(db, (old, old))                               # the database is an hour old; the data files are newer
    assert db_is_stale(db_path=db)
    assert (DATA_DIR / "teams.csv").exists()
