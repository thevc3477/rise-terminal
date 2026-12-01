import pandas as pd

from rise.athlete_value import Assumption, method_ranges
from rise.markets import market


def test_market_names():
    assert market("Brooklyn, New York") == "New York"
    assert market("College Park, Georgia") == "Atlanta"
    assert market("Washington, D.C.") == "Washington"
    assert market("Chicago") == "Chicago"
    assert market("Arlington, Texas", team=True) == "Dallas"
    assert market("Arlington") == "Arlington"          # a hometown stays as entered
    assert market(None) is None and pd.isna(market(float("nan")))


def test_method_with_zero_multiplier_is_switched_off():
    a = {"usd_per_follower": Assumption("usd_per_follower", 0.035, 0.77, "", False, ""),
         "usd_per_pageview": Assumption("usd_per_pageview", 0, 0, "", False, ""),
         "usd_per_undisclosed_deal": Assumption("usd_per_undisclosed_deal", 2500, 5147, "", False, "")}
    m = method_ranges({"avg_daily_pageviews": 500, "social_followers": 1000, "deal_count": 0}, a)
    assert "attention" not in m and "social" in m
