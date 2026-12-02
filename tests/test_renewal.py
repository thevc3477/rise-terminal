"""The renewal pack uses only numbers on record and never fills a gap."""
import pandas as pd

from rise.renewal import renewal_pack, to_report
from rise.reports import to_markdown

T = {
    "teams": pd.DataFrame([{"id": "T1", "name": "One"}, {"id": "T2", "name": "Two"}]),
    "arena_facts": pd.DataFrame([{"team_id": "T1", "arena_name": "Big Hall", "fact": "capacity", "value": 10000.0, "source_url": "https://cap"}]),
    "tv_audiences": pd.DataFrame([{"event": "One v Two", "network": "ABC", "teams": "One vs Two", "avg_viewers": 1500000.0, "label": "Reported", "source_url": "https://tv"}]),
    "fan_interest": pd.DataFrame(columns=["entity", "metric", "date", "value", "source_url"]),
    "athletes": pd.DataFrame(columns=["team_id", "name", "social_followers", "label", "source_url"]),
    "deals": pd.DataFrame(columns=["team_id", "partner"]),
}
GAMES = pd.DataFrame([
    {"team_id": "T1", "date": "2026-06-01", "home_away": "home", "phase": "regular season", "opponent": "Two", "venue": "Big Hall", "attendance": 8000, "source_url": "https://g"},
    {"team_id": "T1", "date": "2026-06-08", "home_away": "home", "phase": "regular season", "opponent": "Two", "venue": "Big Hall", "attendance": 10000, "source_url": "https://g"},
    {"team_id": "T1", "date": "2026-06-15", "home_away": "away", "phase": "regular season", "opponent": "Two", "venue": "Other", "attendance": 20000, "source_url": "https://g"},
    {"team_id": "T1", "date": "2026-09-20", "home_away": "home", "phase": "playoffs", "opponent": "Two", "venue": "Big Hall", "attendance": 10000, "source_url": "https://g"},
])


def test_gate_counts_only_home_regular_season_games():
    p = renewal_pack("T1", T, GAMES)
    assert p["gate"]["games"] == 2 and p["gate"]["average"] == 9000 and p["gate"]["total"] == 18000
    assert round(p["gate"]["fill_pct"]) == 90                     # 9,000 / 10,000, shown as an ESTIMATE
    md = to_markdown(to_report(p, "BankCo"))
    assert "ESTIMATE" in md and "Prepared for BankCo" in md and "https://tv" in md


def test_missing_sections_stay_empty():
    p = renewal_pack("T2", T, GAMES)
    assert p["gate"] == {} and p["views"] == {} and p["momentum"] == {} and p["players"].empty
    assert "Nothing on record" in to_markdown(to_report(p))
