"""What kind of source a link is, and whether RISE may use it.

Tiers shown in the app:
  Official  : regulators, government, universities, press-release wires, league and network press rooms
  News      : publishers, trade press, newsletters (cited by hand or from feeds whose terms allow it)
  Research  : measurement and research firms
  Reference : encyclopedias and public data services (Wikipedia, Wikimedia)
Not allowed at all: wnba.com and team websites. Rows citing them are refused when the data loads.
"""

from __future__ import annotations

from urllib.parse import urlparse

PRESS = ("investors.nike.com", "media.ally.com", "investor.visa.com", "investors.carmax.com", "newsroom.sephora.com",
         "anheuser-busch.com", "newswire.com", "auprosports.com", "blog.google", "nbcuniversal.com", "skydance.com",
         "nielsen.com/news-center", "prnewswire.com", "businesswire.com", "globenewswire.com", "pr.nba.com", "espnpressroom.com", "nbcsportspressbox.com",
         "media.ally.com", "newsroom.", "press.", "investor.", "ir.")
RESEARCH = ("sponsorunited.com", "nielsen.com", "relometrics.com", "zoomph.com", "deloitte.com", "opensponsorship.com", "d3data.sportico.com")
OFFICIAL_TYPES = {"sec_filing", "irs_filing", "press_release", "government", "university"}
TIER = {"sec_filing": "Official", "irs_filing": "Official", "press_release": "Official", "government": "Official", "university": "Official",
        "news": "News", "research_firm": "Research", "encyclopedia": "Reference", "public_data_api": "Reference"}


def host_of(url) -> str:
    return urlparse(url).netloc.lower().replace("www.", "") if isinstance(url, str) else ""


def is_excluded(url) -> bool:
    """wnba.com, stats.wnba.com, WNBA team sites and NBA team pages. The league press-release site pr.nba.com is allowed."""
    h = host_of(url)
    return h.endswith("wnba.com") or (h.endswith("nba.com") and h != "pr.nba.com")


def classify(url: str) -> str:
    host = host_of(url)
    if host.endswith("sec.gov"):
        return "sec_filing"
    if host.endswith("irs.gov") or "propublica.org" in host:
        return "irs_filing"
    if any(p in host for p in PRESS):
        return "press_release"
    if host.endswith(".gov") or host.endswith(".gc.ca") or ".gov." in host:
        return "government"
    if host.endswith(".edu"):
        return "university"
    if "wikimedia.org" in host and "/metrics/" in url:
        return "public_data_api"
    if "wikipedia.org" in host or "wikidata.org" in host or "wikimedia.org" in host:
        return "encyclopedia"
    if any(p in host for p in RESEARCH):
        return "research_firm"
    return "news"


def tier(url) -> str:
    """Official, News, Research or Reference."""
    return TIER.get(classify(url), "News") if isinstance(url, str) and url.startswith("http") else ""
