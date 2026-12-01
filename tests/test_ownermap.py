import pandas as pd

from rise.ownermap import build_edges, connectors, parse_holdings, to_dot


def test_parse_holdings():
    assert parse_holdings("NBA: Team A; NWSL: Team B;") == [("NBA", "Team A"), ("NWSL", "Team B")]
    assert parse_holdings("Some Company") == [(None, "Some Company")]
    assert parse_holdings(None) == [] and parse_holdings("  ") == []


def test_edges_and_connectors():
    teams = pd.DataFrame([{"id": "T1", "name": "Team 1", "league": "WNBA", "label": "Confirmed", "source_url": "https://s/t"}])
    owners = pd.DataFrame([{"team_id": "T1", "owner_or_group": "Owner \"X\"", "role": "Owner", "other_holdings": "NBA: Team 2",
                            "label": "Reported", "source_url": "https://s/o"}])
    e = build_edges(owners, teams)
    assert set(e["to"]) == {"Team 1", "WNBA", "Team 2", "NBA"}
    c = connectors(e)
    assert c.iloc[0]["holding_count"] == 2 and c.iloc[0]["leagues"] == "NBA, WNBA"
    dot = to_dot(e)
    assert dot.startswith("graph G {") and '\\"X\\"' in dot
    assert build_edges(pd.DataFrame(), teams).empty
