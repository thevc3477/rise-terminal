"""Table definitions for the RISE WNBA prototype.

This file is the single source of truth for every table's columns and rules.
The SQL schema (schema.sql), the CSV loader, the validator and the app all read from it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# Confirmed: announced by a party to it, or in a filing.  Reported: a named outlet reports a completed or agreed deal or a figure.
# Rumor: named outlets report talks, bids or "nearing"; nothing agreed.  ESTIMATE: RISE's own calculation, method shown.
LABELS = ("Confirmed", "Reported", "Rumor", "ESTIMATE")
TX_TYPES = ("full sale", "control stake", "minority stake", "expansion award", "investor joins")
TX_STATUS = ("completed", "agreed, pending approval", "in talks", "fell through")
SOURCE_TYPES = ("official", "filing", "news", "api")
INDUSTRIES = ("healthcare", "fashion", "beauty", "tech", "finance", "food & beverage", "auto",
              "media & broadcasting", "sporting goods", "collectibles", "retail", "consumer goods", "gaming & fantasy", "professional services", "sports leagues", "travel", "other")
PARTNER_TYPES = ("nonprofit", "venue", "women-owned business", "creator", "DJ/talent", "media", "community org")
TIE_TYPES = ("hometown", "college", "current team", "past team")
EVENT_TYPES = ("WNBA game", "All-Star", "festival", "community event")
EXPANSION_STATUSES = ("rumored", "bidding", "awarded", "launched", "withdrawn")
NEWS_CATEGORIES = ("deal", "ownership", "expansion", "valuation", "media", "athlete", "other")
NEWS_ENTITY_TYPES = ("team", "athlete", "league", "owner", "city", "brand", "other")
INFLUENCER_KINDS = ("creator", "podcast or show", "media personality", "media brand", "athlete")
INFLUENCER_PLATFORMS = ("Instagram", "TikTok", "YouTube", "X", "Podcast", "Multiple")
CAMPAIGN_PARTNER_TYPES = ("league", "team", "athlete", "event", "other")
CAMPAIGN_METRICS = ("impressions", "views", "engagements", "reach", "followers gained", "sales", "earned media value",
                    "sign-ups", "attendance", "other")
ARENA_FACTS = ("capacity", "year opened", "operator", "other tenant", "other events", "average attendance", "sellouts", "venue change")
TREND_CATEGORIES = ("content", "athletes", "live events", "community", "retail & product", "media", "measurement")
CAMPAIGN_UNITS = ("count", "USD", "percent")

# Columns every data row must have (all tables except the `sources` registry).
COMMON_COLUMNS = ["as_of_date", "source_url", "source_date", "label", "note"]


@dataclass(frozen=True)
class Table:
    name: str
    columns: list[str]                     # value columns, in CSV order (excluding id + common)
    required: list[str] = field(default_factory=list)   # value columns that must be non-blank
    numeric: list[str] = field(default_factory=list)    # numeric columns (blank stays NULL)
    integer: list[str] = field(default_factory=list)    # integer columns
    dates: list[str] = field(default_factory=list)      # ISO YYYY-MM-DD value columns
    enums: dict[str, tuple[str, ...]] = field(default_factory=dict)
    foreign_keys: dict[str, str] = field(default_factory=dict)  # column -> referenced table
    has_common: bool = True                # False only for the sources registry
    order: int = 0                         # load order (parents first)
    require_as_of: bool = False            # as_of_date must be filled
    public_info_only: bool = False         # reject emails / phone numbers in any text field

    @property
    def all_columns(self) -> list[str]:
        cols = ["id"] + self.columns
        if self.has_common:
            cols += COMMON_COLUMNS
        return cols


TABLES: dict[str, Table] = {
    "sources": Table(
        name="sources",
        columns=["url", "publisher", "date", "type", "note"],
        required=["url", "type"],
        dates=["date"],
        enums={"type": SOURCE_TYPES},
        has_common=False,
        order=0,
    ),
    "teams": Table(
        name="teams",
        columns=["name", "city", "league", "start_year", "status", "official_site"],
        required=["name", "league", "status"],
        integer=["start_year"],
        enums={"status": ("active", "expansion")},
        order=1,
    ),
    "owners": Table(
        name="owners",
        # other_holdings: other teams/leagues/businesses, written "League: Name; League: Name"
        columns=["team_id", "owner_or_group", "role", "stake_note", "other_holdings"],
        required=["team_id", "owner_or_group"],
        foreign_keys={"team_id": "teams"},
        order=2,
    ),
    "deals": Table(
        name="deals",
        # team_id OR league must be present (checked in validate.py).
        # industry = one of the fixed INDUSTRIES; category = optional free-text detail (e.g. "regional bank").
        columns=["team_id", "league", "partner", "industry", "category", "deal_type", "value_usd", "start_date", "term"],
        required=["partner", "industry", "deal_type"],
        numeric=["value_usd"],
        dates=["start_date"],
        enums={"industry": INDUSTRIES},
        foreign_keys={"team_id": "teams"},
        order=2,
    ),
    "athletes": Table(
        name="athletes",
        # salary_usd is optional and may only be filled from a Reported source (checked in validate.py).
        columns=["name", "team_id", "position", "salary_usd", "social_followers"],
        required=["name"],
        numeric=["salary_usd"],
        integer=["social_followers"],
        foreign_keys={"team_id": "teams"},
        order=2,
    ),
    "athlete_deals": Table(
        name="athlete_deals",
        columns=["athlete_id", "brand", "industry", "deal_type", "value_usd", "start_date"],
        required=["athlete_id", "brand", "industry", "deal_type"],
        numeric=["value_usd"],
        dates=["start_date"],
        enums={"industry": INDUSTRIES},
        foreign_keys={"athlete_id": "athletes"},
        order=3,
    ),
    "athlete_cited_values": Table(
        name="athlete_cited_values",
        # A value for an athlete published by a media outlet (e.g. an NIL valuation or
        # endorsement-earnings figure). Shown as-is; used as one input to the ESTIMATE range.
        columns=["athlete_id", "outlet", "metric", "value_usd"],
        required=["athlete_id", "outlet", "metric", "value_usd"],
        numeric=["value_usd"],
        foreign_keys={"athlete_id": "athletes"},
        order=3,
    ),
    "valuations": Table(
        name="valuations",
        columns=["team_id", "outlet", "year", "value_usd"],
        required=["team_id", "outlet", "year"],
        numeric=["value_usd"],
        integer=["year"],
        enums={"outlet": ("Sportico", "Forbes")},
        foreign_keys={"team_id": "teams"},
        order=2,
    ),
    "transactions": Table(
        name="transactions",
        # One row per ownership deal. team_id is blank for an expansion team RISE does not track yet (the city is in the note).
        columns=["team_id", "date", "deal_type", "buyer", "seller", "stake_pct", "price_usd", "implied_valuation_usd",
                 "valuation_basis", "co_investors", "control", "status", "scope"],
        required=["date", "deal_type", "buyer", "status"],
        numeric=["stake_pct", "price_usd", "implied_valuation_usd"],
        dates=["date"],
        enums={"deal_type": TX_TYPES, "status": TX_STATUS, "valuation_basis": ("pre-money", "post-money", "not stated"),
               "control": ("yes", "no", "not stated"),
               # "combined with NBA team": the price or valuation covers an NBA team too, so it is not a WNBA team figure
               "scope": ("WNBA team only", "combined with NBA team")},
        foreign_keys={"team_id": "teams"},
        public_info_only=True,
        order=2,
    ),
    "event_bids": Table(
        name="event_bids",
        # Publicly reported spending and commitments on major women's sports events, bids and venues.
        columns=["event", "event_year", "who", "who_type", "place", "what", "amount_usd", "amount_text", "status"],
        required=["event", "who", "who_type", "what", "status"],
        numeric=["amount_usd"],
        integer=["event_year"],
        enums={"who_type": ("city", "state or national government", "host committee", "company", "league or governing body", "team or owner"),
               "status": ("announced", "approved", "proposed", "under construction", "completed", "bid submitted", "awarded")},
        public_info_only=True,
        order=2,
    ),
    "team_revenue": Table(
        name="team_revenue",
        # Revenue as published by an outlet (their estimate) or stated on record. team_id blank = league-wide.
        columns=["team_id", "outlet", "year", "revenue_usd", "operating_income_usd"],
        required=["outlet", "year"],
        numeric=["revenue_usd", "operating_income_usd"],
        integer=["year"],
        foreign_keys={"team_id": "teams"},
        order=2,
    ),
    "arenas": Table(
        name="arenas",
        columns=["team_id", "arena_name", "naming_rights_partner", "owner_entity"],
        required=["team_id", "arena_name"],
        foreign_keys={"team_id": "teams"},
        order=2,
    ),
    "fan_interest": Table(
        name="fan_interest",
        columns=["entity", "metric", "date", "value"],
        required=["entity", "metric", "date"],
        numeric=["value"],
        dates=["date"],
        order=2,
    ),
    # ---- activation planner tables (public info only) ----
    "local_partners": Table(
        name="local_partners",
        columns=["name", "city", "type", "focus_area", "industry", "contact_url"],
        required=["name", "city", "type"],
        enums={"type": PARTNER_TYPES, "industry": INDUSTRIES},
        require_as_of=True,
        public_info_only=True,
        order=1,
    ),
    "athlete_city_ties": Table(
        name="athlete_city_ties",
        columns=["athlete_id", "city", "tie_type"],
        required=["athlete_id", "city", "tie_type"],
        enums={"tie_type": TIE_TYPES},
        foreign_keys={"athlete_id": "athletes"},
        require_as_of=True,
        public_info_only=True,
        order=3,
    ),
    "events": Table(
        name="events",
        columns=["name", "city", "date", "type", "venue"],
        required=["name", "city", "date", "type"],
        dates=["date"],
        enums={"type": EVENT_TYPES},
        require_as_of=True,
        public_info_only=True,
        order=1,
    ),
    "expansion": Table(
        name="expansion",
        columns=["city", "league", "status", "team_id", "team_name", "ownership_group", "expansion_fee_usd",
                 "announced_date", "target_season", "arena"],
        required=["city", "league", "status"],
        numeric=["expansion_fee_usd"],
        integer=["target_season"],
        dates=["announced_date"],
        enums={"status": EXPANSION_STATUSES},
        foreign_keys={"team_id": "teams"},
        require_as_of=True,
        order=2,
    ),
    "news_items": Table(
        name="news_items",
        # A headline you logged by hand, with a link. Store the fact + link, not the article text.
        columns=["date", "headline", "category", "entity_type", "entity", "summary", "image_url",
                 # the news tape: filled by hand when you want to override what RISE reads from the headline
                 "tags", "companies", "amount_usd", "why_it_matters"],
        required=["date", "headline", "category"],
        numeric=["amount_usd"],
        dates=["date"],
        enums={"category": NEWS_CATEGORIES, "entity_type": NEWS_ENTITY_TYPES},
        public_info_only=True,
        order=1,
    ),
    "arena_facts": Table(
        name="arena_facts",
        columns=["team_id", "arena_name", "fact", "value", "text", "season"],
        required=["team_id", "fact"],
        numeric=["value"],
        enums={"fact": ARENA_FACTS},
        foreign_keys={"team_id": "teams"},
        require_as_of=True,
        order=2,
    ),
    "tv_audiences": Table(
        name="tv_audiences",
        columns=["event", "event_date", "network", "teams", "featured_athletes", "avg_viewers", "peak_viewers"],
        required=["event", "avg_viewers"],
        numeric=["avg_viewers", "peak_viewers"],
        dates=["event_date"],
        require_as_of=True,
        order=1,
    ),
    "trends": Table(
        name="trends",
        columns=["trend", "what_it_means", "evidence", "how_to_use_it", "category"],
        required=["trend", "evidence"],
        enums={"category": TREND_CATEGORIES},
        require_as_of=True,
        order=1,
    ),
    "influencers": Table(
        name="influencers",
        columns=["name", "kind", "platform", "handle", "profile_url", "followers", "focus", "city"],
        required=["name", "kind", "platform"],
        numeric=["followers"],
        enums={"kind": INFLUENCER_KINDS, "platform": INFLUENCER_PLATFORMS},
        require_as_of=True,
        public_info_only=True,
        order=1,
    ),
    "campaign_results": Table(
        name="campaign_results",
        columns=["campaign", "brand", "partner", "partner_type", "league", "sport", "start_date", "platforms",
                 "what_they_did", "metric", "value", "unit", "result_text"],
        required=["campaign", "brand", "metric"],
        numeric=["value"],
        dates=["start_date"],
        enums={"partner_type": CAMPAIGN_PARTNER_TYPES, "metric": CAMPAIGN_METRICS, "unit": CAMPAIGN_UNITS},
        require_as_of=True,
        order=1,
    ),
    "activation_metrics": Table(
        name="activation_metrics",
        columns=["deal_id", "goal", "metric", "result", "renew_decision"],
        required=["deal_id", "metric"],
        foreign_keys={"deal_id": "deals"},
        order=3,
    ),
}


def load_order() -> list[Table]:
    return sorted(TABLES.values(), key=lambda t: t.order)


def is_example(row_id: str | None) -> bool:
    """EXAMPLE rows use ids starting with 'EX-' so they can be hidden or deleted easily."""
    return bool(row_id) and str(row_id).upper().startswith("EX-")
