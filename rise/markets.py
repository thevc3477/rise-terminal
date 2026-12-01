"""One name per market, so 'Brooklyn' and 'New York', or 'Arlington' (Wings) and 'Dallas', match up.

Source rows keep whatever city they were entered with; this only affects how cities are matched
and shown in the Planner, Brand fit, Reports and Ask RISE.
"""

from __future__ import annotations

ALIASES = {
    "brooklyn": "New York", "new york city": "New York", "nyc": "New York",
    "college park": "Atlanta",
    "washington d.c.": "Washington", "washington dc": "Washington",
    "san francisco bay area": "San Francisco", "oakland": "San Francisco",
}
# Only applied to TEAM locations (not hometowns): Arlington, Texas is the Wings' market, Dallas.
TEAM_ALIASES = {"arlington": "Dallas"}


def market(city, team: bool = False):
    """Canonical market name for a city. Drops ', State' and '(notes)'. Non-strings pass through."""
    if not isinstance(city, str) or not city.strip():
        return city
    base = city.split(",")[0].split("(")[0].strip()
    key = base.lower()
    if key in ALIASES:
        return ALIASES[key]
    if team and key in TEAM_ALIASES:
        return TEAM_ALIASES[key]
    return base
