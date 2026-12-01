import pandas as pd

from rise.brandfit import GOAL_WEIGHTS, rank_athletes, rank_events, rank_teams

TEAMS = pd.DataFrame([{"id": "T1", "name": "Team", "city": "Chicago", "source_url": "https://s/t", "label": "Confirmed"}])
ATH = pd.DataFrame([
    {"id": "P1", "name": "A", "team_id": "T1", "social_followers": 100, "source_url": "https://s/a", "label": "Confirmed"},
    {"id": "P2", "name": "B", "team_id": None, "social_followers": None, "source_url": "https://s/b", "label": "Confirmed"},
])
TIES = pd.DataFrame(columns=["athlete_id", "city", "tie_type", "source_url", "label"])
AD = pd.DataFrame([{"athlete_id": "P2", "brand": "X", "industry": "beauty", "source_url": "https://s/d", "label": "Reported"}])


def test_score_is_sum_of_points_times_weights():
    r = rank_athletes("beauty", "Chicago", "sales", ATH, TIES, AD, TEAMS)
    w = GOAL_WEIGHTS["sales"]
    for _, row in r.iterrows():
        assert row["score"] == row["city_pts"] * w["city"] + row["industry_pts"] * w["industry"] + row["reach_pts"] * w["reach"]
        assert row["why"] and row["sources"]
    a = r[r["name"] == "A"].iloc[0]
    assert a["city_pts"] == 3 and a["industry_pts"] == 0
    b = r[r["name"] == "B"].iloc[0]
    assert b["city_pts"] == 0 and b["industry_pts"] == 1 and b["reach_pts"] == 0 and "no follower data" in b["why"]


def test_teams_and_events_rank_only_recorded_rows():
    deals = pd.DataFrame(columns=["team_id", "industry", "partner", "source_url", "label"])
    fi = pd.DataFrame(columns=["entity", "metric", "value"])
    t = rank_teams("auto", "Chicago", "awareness", TEAMS, deals, fi)
    assert len(t) == 1 and t.iloc[0]["city_pts"] == 3 and "category may be open" in t.iloc[0]["why"]
    assert rank_events("Chicago", "awareness", pd.DataFrame()).empty
