import pandas as pd

from rise.whitespace import CATEGORIES, category_summary, coverage, league_partners, team_grid, team_view

TEAMS = pd.DataFrame([{"id": "T1", "name": "One"}, {"id": "T2", "name": "Two"}])
DEALS = pd.DataFrame([{"team_id": "T1", "partner": "BankCo", "industry": "finance"},
                      {"team_id": "T1", "partner": "BankCo", "industry": "finance"},
                      {"team_id": None, "partner": "LeagueCar", "industry": "auto"}])
ADEALS = pd.DataFrame([{"brand": "ShoeCo", "industry": "fashion"}, {"brand": "BankCo", "industry": "finance"}])


def test_none_on_record_is_not_called_open():
    g = team_grid(DEALS, TEAMS)
    s = category_summary(g, league_partners(DEALS), ADEALS)
    fin = s[s["category"] == "finance"].iloc[0]
    assert fin["teams_with"] == 1 and fin["teams_without"] == ["Two"]
    v = team_view("T2", g, s)
    row = v[v["category"] == "finance"].iloc[0]
    assert row["status"] == "none on record" and row["others_with"] == 1
    assert set(v["status"]) <= {"partner on record", "none on record"}


def test_league_partner_and_athlete_brands_are_shown_separately():
    s = category_summary(team_grid(DEALS, TEAMS), league_partners(DEALS), ADEALS)
    assert s[s["category"] == "auto"].iloc[0]["league_partners"] == ["LeagueCar"]
    assert s[s["category"] == "fashion"].iloc[0]["athlete_only_brands"] == ["ShoeCo"]
    assert "BankCo" not in s[s["category"] == "finance"].iloc[0]["athlete_only_brands"]     # already a team partner
    assert "other" not in CATEGORIES


def test_coverage_counts_distinct_partners():
    c = coverage(DEALS, TEAMS)
    assert dict(zip(c["team_id"], c["deals_on_record"])) == {"T1": 1, "T2": 0}
    assert c[c["team_id"] == "T2"]["rating"].iloc[0] == "thin"
