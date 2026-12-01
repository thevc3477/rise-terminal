import pandas as pd

from rise.brief import to_markdown, to_pdf
from rise.planner import build_plan
from rise.tables import TABLES
from rise.validate import validate_row

KNOWN = {"athletes": {"P1"}}


def partner(**over):
    row = {"id": "LP1", "name": "Org", "city": "Chicago", "type": "nonprofit", "focus_area": "", "industry": "",
           "contact_url": "https://org.example.org", "as_of_date": "2026-01-01", "source_url": "https://example.org/s",
           "source_date": "", "label": "Confirmed", "note": ""}
    row.update(over)
    return row


def test_partner_contact_must_be_public_website():
    assert validate_row(TABLES["local_partners"], partner(contact_url="mailto:a@b.com"), KNOWN)[0] is None
    assert validate_row(TABLES["local_partners"], partner(contact_url="tel:3125551234"), KNOWN)[0] is None
    assert validate_row(TABLES["local_partners"], partner(), KNOWN)[0] is not None


def test_no_emails_or_phones_in_text_fields():
    assert validate_row(TABLES["local_partners"], partner(note="call 312-555-1234"), KNOWN)[0] is None
    assert validate_row(TABLES["local_partners"], partner(focus_area="email jane@example.com"), KNOWN)[0] is None


def test_planner_tables_need_as_of_date():
    assert validate_row(TABLES["local_partners"], partner(as_of_date=""), KNOWN)[0] is None


def test_partner_type_enum():
    assert validate_row(TABLES["local_partners"], partner(type="bank"), KNOWN)[0] is None


def _tables():
    return {
        "teams": pd.DataFrame([{"id": "T1", "city": "Chicago"}]),
        "athletes": pd.DataFrame([
            {"id": "P1", "name": "A", "team_id": "T1", "source_url": "https://s/a", "label": "Confirmed"},
            {"id": "P2", "name": "B", "team_id": None, "source_url": "https://s/b", "label": "Confirmed"},
            {"id": "P3", "name": "C", "team_id": None, "source_url": "https://s/c", "label": "Confirmed"},
        ]),
        "athlete_city_ties": pd.DataFrame([
            {"athlete_id": "P2", "city": "chicago ", "tie_type": "college", "source_url": "https://s/t", "label": "Reported"},
        ]),
        "athlete_deals": pd.DataFrame([
            {"athlete_id": "P2", "brand": "X", "industry": "beauty", "source_url": "https://s/d", "label": "Reported"},
        ]),
        "local_partners": pd.DataFrame([
            {"id": "L1", "name": "Shop", "city": "Chicago", "type": "women-owned business", "focus_area": None,
             "industry": "beauty", "contact_url": None, "source_url": "https://s/l1", "label": "Confirmed"},
            {"id": "L2", "name": "Elsewhere", "city": "Denver", "type": "nonprofit", "focus_area": None,
             "industry": None, "contact_url": None, "source_url": "https://s/l2", "label": "Confirmed"},
        ]),
        "events": pd.DataFrame([
            {"id": "E1", "name": "Game", "city": "Chicago", "date": "2099-06-01", "type": "WNBA game", "venue": None,
             "source_url": "https://s/e1", "label": "Confirmed"},
        ]),
    }


def test_plan_uses_only_recorded_data_and_explains_why():
    plan = build_plan("Chicago", "sales", "beauty", "E1", _tables())
    assert set(plan.athletes["athlete"]) == {"A", "B"}          # C has no Chicago tie -> not suggested
    assert plan.athletes["why"].str.len().gt(0).all() and plan.athletes["sources"].str.len().gt(0).all()
    assert list(plan.partners["name"]) == ["Shop"]               # Denver partner excluded, nothing invented
    assert "why" in plan.partners and plan.partners.iloc[0]["contact_url"] is None   # blank stays blank
    assert plan.events.iloc[0]["why"].startswith("selected event")
    assert plan.checklist["renew_drop_rule"].str.len().gt(0).all()


def test_empty_city_returns_notes_not_inventions():
    plan = build_plan("Nowhere", "awareness", "tech", None, _tables())
    assert plan.athletes.empty and plan.partners.empty and plan.events.empty and len(plan.notes) == 3


def test_exports():
    plan = build_plan("Chicago", "sales", "beauty", "E1", _tables())
    md = to_markdown(plan)
    assert "# Activation brief: Chicago" in md and "https://s/l1" in md
    pdf = to_pdf(plan)
    assert pdf[:4] == b"%PDF"
