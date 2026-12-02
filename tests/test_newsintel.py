"""The news tape reads only what is printed in the headline."""
import pandas as pd

from rise.newsintel import Names, amounts, enrich, is_womens_sports, money_moves, tag_headline

TEAMS = pd.DataFrame([{"id": "T-SKY", "name": "Chicago Sky"}, {"id": "T-FEV", "name": "Indiana Fever"}])
ATH = pd.DataFrame([{"id": "P-AR", "name": "Angel Reese"}])
DEALS = pd.DataFrame([{"id": "D-1", "partner": "CarCo", "team_id": "T-FEV", "industry": "auto"}])
ADEALS = pd.DataFrame([{"id": "AD-1", "brand": "Reese's", "athlete_id": "P-AR", "industry": "food & beverage"},
                       {"id": "AD-2", "brand": "State Farm", "athlete_id": "P-AR", "industry": "finance"}])
NAMES = Names(TEAMS, ATH, DEALS, ADEALS)


def test_amounts_only_what_is_printed():
    assert amounts("Sparks near record $750M sale") == [750_000_000]
    assert amounts("Deal worth $2.2 billion over 11 years, $200 million a year") == [2_200_000_000, 200_000_000]
    assert amounts("Fever win by 20") == []


def test_tags_can_be_more_than_one():
    tags = tag_headline("Liberty sell minority stake at record $450M valuation")
    assert ("Deals and money", "valuation") in tags and ("Ownership and capital", "investor stake") in tags
    assert tag_headline("Georgia Tech coach talks defence") == []          # 'Tech' the school is not the tech industry


def test_any_womens_sport_counts():
    assert is_womens_sports("NWSL signs new media rights deal")
    assert is_womens_sports("Why women's sports sponsorship keeps growing")
    assert not is_womens_sports("Lakers trade for a center")


def test_names_avoid_lookalikes():
    assert NAMES.find("How Angel Reese's playmaking lifted the Sky")["brands"] == []          # not the candy brand
    assert NAMES.find("Finals Game 6 at State Farm Arena")["brands"] == []                    # a venue, not a deal
    assert NAMES.find("WNBA: Fever add CarCo as jersey patch partner") == {
        "teams": ["Indiana Fever"], "athletes": [], "brands": ["CarCo"], "leagues": ["WNBA"]}


def test_enrich_links_deals_and_hand_note_wins():
    news = pd.DataFrame([
        {"date": "2026-12-01", "headline": "WNBA: Fever add CarCo as jersey patch partner in $5M deal", "why_it_matters": "", "amount_usd": None},
        {"date": "2026-12-01", "headline": "Fever beat Sky", "why_it_matters": "My note", "amount_usd": 123456.0},
    ])
    t = enrich(news, NAMES, DEALS, ADEALS)
    assert t.loc[0, "deal_ids"] == ["D-1"] and t.loc[0, "amount"] == 5_000_000 and t.loc[0, "why_auto"]
    assert "auto" in " ".join(t.loc[0, "tags"])
    assert t.loc[1, "why"] == "My note" and not t.loc[1, "why_auto"] and t.loc[1, "amount_from"] == "entered by hand"
    moves = money_moves(t, "2026-12-02")
    assert list(moves["amount"]) == [5_000_000]
