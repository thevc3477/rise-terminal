import pandas as pd

from rise.pricing import find_comparables, position, range_summary

D = pd.DataFrame([
    {"deal_kind": "athlete deal", "industry": "beauty", "deal_type": "Endorsement", "value_usd": 100.0},
    {"deal_kind": "athlete deal", "industry": "beauty", "deal_type": "Endorsement", "value_usd": None},
    {"deal_kind": "team / league deal", "industry": "finance", "deal_type": "Jersey patch", "value_usd": 500.0},
])


def test_only_disclosed_values_are_comparables():
    c = find_comparables(D, None, "beauty", None)
    assert len(c) == 1 and c.iloc[0]["value_usd"] == 100.0


def test_no_comparables_returns_nothing():
    c = find_comparables(D, None, "auto", None)
    assert c.empty and range_summary(c) is None


def test_range_and_position():
    s = range_summary(find_comparables(D, None, None, None))
    assert (s["low"], s["high"], s["count"]) == (100.0, 500.0, 2) and s["mid_low"] is None
    assert position(50, s).startswith("below") and position(300, s).startswith("inside") and position(900, s).startswith("above")
