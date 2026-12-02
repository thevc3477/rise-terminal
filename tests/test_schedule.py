"""The calendar reader takes dates and opponents only, from both page layouts Wikipedia has used."""
from rise.schedule import page_title, parse_games

NEW = """{{WNBA game log start|Indiana Fever|pre-season=yes|end_year=2026}}
|- {{Game-won}}
| 1
| April 25
| @ [[2026 New York Liberty season|New York]]
| [https://example.org W 109-91]
{{WNBA game log end|IND}}
{{WNBA game log start|Indiana Fever|end_year=2026}}
|- {{game-won}}
| bgcolor=#FED8B1| 9
| [[WNBA Commissioner's Cup|June 4]]
| [[2026 Atlanta Dream season|Atlanta]]
| [https://example.org W 83-71]
| [[Caitlin Clark]] (24)
| [[Gainbridge Fieldhouse]] <br> 17,274
| 9-4
{{WNBA game log end|IND}}"""
OLD = """{{WNBA game log start|Indiana Fever|playoffs=yes|end_year=2016}}
|- bgcolor="bbffbb"
| 1 || September 21, 2016<br>6:00 pm || [[2016 Phoenix Mercury season|Phoenix]] || [https://example.org L 78-89] || x
{{WNBA game log end|IND}}"""


def test_new_layout():
    g = parse_games(NEW, 2026)
    assert [(x["date"], x["home_away"], x["opponent"], x["phase"]) for x in g] == [
        ("2026-04-25", "away", "New York", "preseason"), ("2026-06-04", "home", "Atlanta", "regular season")]
    assert g[1]["venue"] == "Gainbridge Fieldhouse" and g[1]["attendance"] == 17274        # the gate is business data
    assert g[0]["attendance"] == ""                                                        # not given: left blank


def test_old_layout_and_no_scores_kept():
    g = parse_games(OLD, 2016)
    assert [(x["date"], x["home_away"], x["opponent"], x["phase"]) for x in g] == [("2016-09-21", "home", "Phoenix", "playoffs")]
    assert "78" not in str(g) and "89" not in str(g)                                       # the score is never kept


def test_page_title_follows_franchise_names():
    assert page_title({"name": "Las Vegas Aces", "start_year": "2018"}, 2016) == "2016 San Antonio Stars season"
    assert page_title({"name": "Golden State Valkyries", "start_year": "2025"}, 2020) is None
    assert page_title({"name": "Indiana Fever", "start_year": "2000"}, 2019) == "2019 Indiana Fever season"
