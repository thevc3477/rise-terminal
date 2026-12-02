import pandas as pd

from rise.finance import deal_multiple, multiples

TEAMS = pd.DataFrame([{"id": "T1", "name": "One"}, {"id": "T2", "name": "Two"}])
VAL = pd.DataFrame([{"team_id": "T1", "outlet": "Sportico", "year": 2026, "value_usd": 300e6, "source_url": "https://v"},
                    {"team_id": "T2", "outlet": "Sportico", "year": 2026, "value_usd": None, "source_url": "https://v"},
                    {"team_id": "T1", "outlet": "Forbes", "year": 2026, "value_usd": 280e6, "source_url": "https://f"}])
REV = pd.DataFrame([{"team_id": "T1", "outlet": "Sportico", "year": 2026, "revenue_usd": 30e6, "source_url": "https://r"},
                    {"team_id": "T2", "outlet": "Sportico", "year": 2026, "revenue_usd": 20e6, "source_url": "https://r"},
                    {"team_id": None, "outlet": "Sportico", "year": 2026, "revenue_usd": 400e6, "source_url": "https://r"}])


def test_multiple_needs_both_published_numbers_from_the_same_outlet():
    m = multiples(VAL, REV, TEAMS)
    assert len(m) == 1                                   # T2 has no valuation; Forbes has no revenue; league row is skipped
    assert m.loc[0, "multiple"] == 10 and m.loc[0, "label"] == "ESTIMATE" and m.loc[0, "method"]


def test_deal_multiple_never_extrapolates():
    out = deal_multiple("T1", "2026-11-19", 750e6, REV)
    assert out["multiple"] == 25 and out["season"] == 2025 and out["label"] == "ESTIMATE"
    assert deal_multiple("T1", "2021-02-26", 10e6, REV) is None          # no revenue published for then
    assert deal_multiple("T1", "2026-11-19", None, REV) is None          # no stated valuation
