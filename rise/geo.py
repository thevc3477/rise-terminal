"""Approximate city-centre positions, for drawing an athlete's city ties on a map.

Display only: these are not data points and carry no source. A city missing here is listed but not drawn.
"""

from __future__ import annotations

CITY = {
    "Arlington": (38.880, -77.107), "Atlanta": (33.749, -84.388), "Baltimore": (39.290, -76.612),
    "Baton Rouge": (30.451, -91.187), "Beaverton": (45.487, -122.804), "Berlin": (52.520, 13.405),
    "Brooklyn": (40.678, -73.944), "New York": (40.713, -74.006), "Broomall": (39.981, -75.357),
    "Centennial": (39.579, -104.877), "Chicago": (41.878, -87.630), "Cincinnati": (39.103, -84.512),
    "Cleveland": (41.499, -81.694), "College Park": (33.653, -84.449), "Columbia": (34.000, -81.035),
    "Columbus": (39.961, -82.999), "Cypress": (29.969, -95.697), "Dallas": (32.777, -96.797),
    "Detroit": (42.331, -83.046), "Durham": (35.994, -78.899), "Eastchester": (40.958, -73.808),
    "Erie": (42.129, -80.085), "Eugene": (44.052, -123.087), "Evanston": (42.045, -87.688),
    "Folkston": (30.831, -82.010), "Fort Worth": (32.755, -97.331), "Freeport": (26.533, -78.697),
    "Harrisburg": (40.273, -76.887), "Hopkins": (33.904, -80.877), "Houston": (29.760, -95.370),
    "Indianapolis": (39.768, -86.158), "Iowa City": (41.661, -91.530), "Kingston": (44.231, -76.486),
    "Knoxville": (35.961, -83.921), "Las Vegas": (36.170, -115.140), "Lexington": (38.041, -84.504),
    "Lincolnwood": (42.005, -87.730), "Los Angeles": (34.052, -118.244), "Marietta": (33.953, -84.550),
    "Milwaukee": (43.039, -87.906), "Minneapolis": (44.978, -93.265), "Montes Claros": (-16.735, -43.862),
    "Newton": (42.337, -71.209), "North Syracuse": (43.135, -76.130), "O'Fallon": (38.811, -90.700),
    "Philadelphia": (39.953, -75.165), "Phillipsburg": (40.694, -75.190), "Phoenix": (33.448, -112.074),
    "Piscataway": (40.499, -74.399), "Portland": (45.515, -122.679), "Poway": (32.963, -117.036),
    "Princeton": (40.357, -74.667), "San Francisco": (37.775, -122.419), "Sandersville": (32.981, -82.810),
    "Savannah": (32.081, -81.091), "Seattle": (47.606, -122.332), "South Bend": (41.676, -86.252),
    "Spokane": (47.659, -117.426), "St. Thomas": (18.338, -64.894), "Stanford": (37.428, -122.170),
    "Stockton": (37.958, -121.291), "Storrs": (41.808, -72.249), "Tampa": (27.951, -82.457),
    "Toronto": (43.653, -79.383), "Uncasville": (41.434, -72.110), "Waco": (31.549, -97.147),
    "Walnut Creek": (37.910, -122.065), "Washington": (38.907, -77.037), "Wenatchee": (47.423, -120.310),
    "West Des Moines": (41.577, -93.711), "Winston-Salem": (36.100, -80.244), "Yaounde": (3.848, 11.502),
}
# Same city name, different place, for a specific athlete.
OVERRIDES = {
    ("Sophie Cunningham", "Columbia"): (38.951, -92.334),     # Columbia, Missouri
    ("Paige Bueckers", "Hopkins"): (44.925, -93.463),         # Hopkins, Minnesota
}


def locate(city, athlete: str = ""):
    """(lat, lon) for a city, or None when it is not in the list."""
    if not isinstance(city, str):
        return None
    base = city.split(",")[0].strip()
    return OVERRIDES.get((athlete, base)) or CITY.get(base)
