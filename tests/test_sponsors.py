from datetime import date

import pandas as pd

from rise.sponsors import INDICATORS, MAX_SCORE, find_sponsors, reason

TEAMS = pd.DataFrame([{"id": "T1", "name": "Alpha"}, {"id": "T2", "name": "Beta"}])
ATH = pd.DataFrame([{"id": "A1", "name": "Player One", "team_id": "T1"}])
DEALS = pd.DataFrame([
    {"team_id": "T1", "league": None, "partner": "BankCo", "industry": "finance", "deal_type": "Jersey patch", "value_usd": None, "start_date": None, "source_url": "u1", "label": "Reported"},
    {"team_id": "T2", "league": None, "partner": "CarCo", "industry": "auto", "deal_type": "Jersey patch", "value_usd": 5_000_000, "start_date": "2026-03-01", "source_url": "u2", "label": "Reported"},
    {"team_id": None, "league": "WNBA", "partner": "CarCo", "industry": "auto", "deal_type": "League sponsorship", "value_usd": None, "start_date": None, "source_url": "u3", "label": "Confirmed"},
    {"team_id": "T2", "league": None, "partner": "LoanCo", "industry": "finance", "deal_type": "Team sponsorship", "value_usd": None, "start_date": "2020-01-01", "source_url": "u4", "label": "Reported"},
])
ADEALS = pd.DataFrame([
    {"athlete_id": "A1", "brand": "BankCo", "industry": "finance", "deal_type": "Endorsement", "value_usd": None, "start_date": None, "source_url": "u5", "label": "Confirmed"},
    {"athlete_id": "A1", "brand": "ShoeCo", "industry": "fashion", "deal_type": "Endorsement", "value_usd": None, "start_date": None, "source_url": "u6", "label": "Confirmed"},
])
NEWS = pd.DataFrame([{"date": "2026-06-01", "headline": "CarCo extends its league deal"},
                     {"date": "2026-06-02", "headline": "Scarcology is not a brand"}])
TODAY = date(2026, 7, 1)


def test_scores_use_every_indicator():
    assert sum(mx for _, _, mx, _ in INDICATORS) == MAX_SCORE
    r = find_sponsors("team", "T1", DEALS, ADEALS, TEAMS, ATH, news=NEWS, today=TODAY)
    assert list(r["current"]["brand"]) == ["BankCo"]
    p = r["prospects"].set_index("brand")
    assert "BankCo" not in p.index                         # already a partner
    car = p.loc["CarCo"]                                   # open 3 + reach(2) 1 + league 1 + spend 1 + recent 1 + news 1
    assert car["score"] == 8 and car["disclosed_usd"] == 5_000_000 and car["news_mentions"] == 1
    shoe = p.loc["ShoeCo"]                                 # open 3 + sponsors the team's own athlete 2
    assert shoe["score"] == 5 and shoe["your_people"] == "Player One"
    loan = p.loc["LoanCo"]                                 # finance is taken, old deal, no news
    assert loan["score"] == 0 and not loan["open_category"]
    assert list(r["prospects"]["brand"]) == ["CarCo", "ShoeCo", "LoanCo"]
    assert "looks open" in reason(car) and "exclusivity" in reason(loan) and "Player One" in reason(shoe)


def test_athlete_side_and_empty():
    r = find_sponsors("athlete", "A1", DEALS, ADEALS, TEAMS, ATH, industry="auto", today=TODAY)
    assert list(r["prospects"]["brand"]) == ["CarCo"] and r["prospects"].iloc[0]["yours_pts"] == 0
    r2 = find_sponsors("athlete", "A1", DEALS.assign(team_id=["T1", "T1", None, "T2"]), ADEALS, TEAMS, ATH, today=TODAY)
    assert r2["prospects"].set_index("brand").loc["CarCo", "yours_pts"] == 2      # CarCo now sponsors the athlete's team
    empty = find_sponsors("team", "T1", DEALS.iloc[0:0], ADEALS.iloc[0:0], TEAMS, ATH, today=TODAY)
    assert empty["prospects"].empty and empty["current"].empty
