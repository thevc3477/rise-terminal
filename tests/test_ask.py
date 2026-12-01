import sqlite3

import pandas as pd
import pytest

from pathlib import Path

from rise import load as load_mod
from rise.ask import NO_ANSWER, answer
from rise.athlete_value import load_assumptions
from rise.tables import TABLES

EXAMPLES = Path(__file__).parent / "fixtures" / "example_data"


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    p = tmp_path_factory.mktemp("d") / "t.db"
    old = load_mod.REJECTS_PATH
    load_mod.REJECTS_PATH = p.parent / "rej.csv"
    load_mod.load_all(data_dir=EXAMPLES, db_path=p)
    load_mod.REJECTS_PATH = old
    with sqlite3.connect(p) as c:
        t = {n: pd.read_sql_query(f"SELECT * FROM {n}", c) for n in TABLES}
        vi = pd.read_sql_query("SELECT * FROM athlete_value_inputs", c)
    return t, vi


def test_owner_question(db):
    t, vi = db
    a = answer("Who owns the Example City Comets?", t)
    assert "Example Holdings LLC" in a.text and a.sections and "source_url" in a.sections[0][1]


def test_unknown_question_says_it_cannot_answer(db):
    t, vi = db
    assert answer("Who won the 1998 finals?", t).text == NO_ANSWER
    assert answer("What is the capital of France?", t).sections == []


def test_athlete_worth_is_a_range_not_a_number(db):
    t, vi = db
    a = answer("What is Example Player A worth?", t, load_assumptions(), vi)
    assert "does not give a single worth" in a.text and "ESTIMATE range" in a.text


def test_city_and_industry(db):
    t, vi = db
    assert "awarded" in answer("What's the expansion status in Sample Town?", t).text
    assert "finance:" in answer("Which finance deals are on record?", t).text


def test_blank_salary_is_reported_as_missing(db):
    t, vi = db
    assert "no reported salary on record" in answer("What is Example Player A's salary?", t).text
