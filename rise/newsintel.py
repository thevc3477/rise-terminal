"""The news tape: read each headline the way a trader reads the tape.

For every news item this works out, from the headline only (never the article text):
- category tags (one or more) in seven groups,
- the teams, athletes, leagues and companies named,
- any dollar figure printed in the headline (the source is the headline's own link),
- a short "why it matters to investors" note,
- which deals already in RISE the item relates to.

Everything here is a rule, not a guess: a tag appears only when its words are in the headline, a dollar figure
only when it is printed there. A note written by hand in the data always wins over the automatic one.
"""

from __future__ import annotations

import functools
import html
import re

import pandas as pd

# group -> tag -> words that switch the tag on (whole words; a trailing "s" is allowed)
TAGS: dict[str, dict[str, tuple[str, ...]]] = {
    "Deals and money": {
        "sponsorship": ("sponsor", "sponsorship", "partnership", "partners with", "partner with", "jersey patch", "official partner",
                        "presenting partner", "multiyear deal", "multi-year deal", "brand deal", "teams up with", "inks deal", "signs deal"),
        "media rights": ("media rights", "media portfolio", "rights deal", "rights", "renews", "tv deal", "broadcast deal", "rights fee", "media deal", "streaming deal"),
        "naming rights": ("naming rights", "arena name", "stadium name", "renamed"),
        "ticketing": ("ticket", "ticketing", "season tickets", "sellout", "sell-out", "sold out", "resale"),
        "attendance": ("attendance", "crowd", "attendance record", "fans attend"),
        "revenue": ("revenue", "profit", "profitable", "earnings", "sales record", "merchandise", "merch"),
        "valuation": ("valuation", "valued at", "values", "worth", "most valuable", "team value"),
    },
    "Ownership and capital": {
        "team sale": ("sale of", "sale to", "nearing sale", "to sell", "sells", "sold to", "buys", "bought", "to buy", "acquire", "acquires",
                      "acquisition", "purchase of", "new owner", "ownership group", "majority owner", "controlling stake"),
        "investor stake": ("stake", "minority stake", "investor", "invests", "investment", "invest in", "backs", "backer", "owner", "ownership"),
        "expansion fee": ("expansion fee", "expansion bid", "expansion price"),
        "funding round": ("funding round", "raises $", "raised $", "series a", "series b", "series c", "seed round", "capital raise", "funding"),
        "private equity": ("private equity", "pe firm", "sixth street", "arctos", "ares", "carlyle", "kkr", "sovereign wealth", "institutional investor"),
        "SPAC": ("spac", "ipo", "goes public", "going public", "public offering"),
    },
    "Brands by industry": {
        "fashion": ("apparel", "fashion", "sneaker", "signature shoe", "footwear", "collab", "clothing line", "jersey sales"),
        "beauty": ("beauty", "skincare", "skin care", "makeup", "cosmetics", "haircare", "hair care", "fragrance"),
        "health and wellness": ("health", "wellness", "hospital", "healthcare", "fitness", "nutrition", "mental health"),
        "finance and banking": ("bank", "banking", "insurance", "fintech", "credit card", "financial services", "crypto", "wealth management"),
        "tech": ("technology", "tech company", "tech giant", "software", "streaming platform", "app", "artificial intelligence", "wearable"),
        "food and beverage": ("beverage", "restaurant", "snack", "drink", "beer", "food", "coffee", "sports drink"),
        "auto": ("automaker", "automotive", "car brand", "electric vehicle", "dealership"),
        "betting and prediction markets": ("betting", "sportsbook", "wager", "prediction market", "odds", "gambling", "bettor", "parlay",
                                           "kalshi", "polymarket", "draftkings", "fanduel", "betmgm", "prizepicks"),
    },
    "Athletes": {
        "NIL": ("nil", "nil deal", "name, image and likeness", "collective"),
        "endorsement": ("endorsement", "endorses", "ambassador", "signs with", "signature shoe", "brand deal", "campaign", "equity deal"),
        "contract": ("contract", "salary", "salaries", "supermax", "re-signs", "highest-paid", "max deal"),
        "CBA and labor": ("cba", "collective bargaining", "union", "wnbpa", "lockout", "strike", "labor", "work stoppage", "opt out", "revenue sharing"),
        "injury": ("injury", "injured", "acl", "surgery", "out for season", "sidelined"),
        "trade": ("trade", "traded", "trades"),
        "transfer": ("transfer", "transfer portal", "transfers", "transfer fee"),
        "retirement": ("retire", "retires", "retirement", "retiring"),
    },
    "Leagues and policy": {
        "new league": ("new league", "league launch", "launches league", "inaugural season", "startup league", "rival league"),
        "expansion": ("expansion", "expansion team", "expansion franchise", "new franchise", "relocation", "relocate", "relocating"),
        "rule change": ("rule change", "new rule", "rules committee", "salary cap", "charter flights", "roster size"),
        "Title IX": ("title ix",),
        "legislation": ("legislation", "lawsuit", "sues", "ruling", "antitrust", "settlement", "congress", "senate", "ncaa v", "house v"),
        "broadcast deal": ("broadcast", "broadcast deal", "games on", "to air", "will air", "tv schedule", "national tv"),
    },
    "Media and audience": {
        "TV ratings": ("ratings", "viewership", "viewers", "most-watched", "most watched", "audience record", "nielsen"),
        "streaming": ("streaming", "streams", "prime video", "peacock", "espn+", "paramount+"),
        "social growth": ("followers", "social media", "tiktok", "instagram", "engagement", "subscribers"),
        "viral moment": ("viral", "goes viral", "trending", "meme"),
    },
    "Macro": {
        "consumer spending": ("consumer spending", "consumer confidence", "retail sales", "inflation", "tariff", "tariffs"),
        "ad market": ("ad market", "ad spend", "ad spending", "advertising spend", "upfront", "upfronts", "ad revenue", "advertisers",
                      "sponsorship spending", "marketing budget", "marketing budgets"),
        "economy": ("recession", "economy", "interest rates", "layoffs", "stock market", "downturn"),
    },
}
GROUPS = list(TAGS)
# Groups that count as business news (the "Athletes" group counts only for its money tags).
MONEY_ATHLETE_TAGS = {"NIL", "endorsement", "contract", "CBA and labor", "transfer"}

# RISE deal industries -> the brand-industry tag they map to
INDUSTRY_TAG = {"fashion": "fashion", "beauty": "beauty", "healthcare": "health and wellness", "finance": "finance and banking",
                "tech": "tech", "food & beverage": "food and beverage", "auto": "auto", "gaming & fantasy": "betting and prediction markets"}

# women's sports leagues and bodies, matched in any letter case
LEAGUES = {
    "WNBA": ("wnba",), "NWSL": ("nwsl",), "PWHL": ("pwhl",), "LPGA": ("lpga",), "WTA": ("wta",), "Unrivaled": ("unrivaled",),
    "Athletes Unlimited": ("athletes unlimited", "ausl"), "LOVB": ("lovb", "league one volleyball"),
    "Pro Volleyball Federation": ("pro volleyball federation", "major league volleyball"), "WSL": ("women's super league", "wsl"),
    "NCAA women's": ("ncaa women", "women's college", "women's march madness", "women's final four", "women's tournament"),
    "Women's World Cup": ("women's world cup", "uswnt"), "TGL / golf": ("solheim cup",), "Olympics": ("olympic",),
}
WOMENS_WORDS = ("women's sport", "womens sport", "women's basketball", "women's soccer", "women's hockey", "women's golf",
                "women's tennis", "women's volleyball", "women's football", "women's rugby", "women's cricket", "women's league",
                "women's team", "female athlete", "women athletes", "title ix", "women's pro", "women's game", "angel city",
                "women's softball", "women's flag", "women in sport")

# One-word names that are also everyday words: only counted when the headline clearly is about the league or a deal.
AMBIGUOUS_TEAMS = {"Sun", "Sky", "Dream", "Wings", "Storm", "Fire", "Tempo", "Mercury", "Liberty", "Aces", "Sparks"}
AMBIGUOUS_BRANDS = {"Coach", "Target", "Chase", "Gap", "Dove", "Ally", "Ion", "Express", "Stanley"}
_DEAL_HINT = re.compile(r"deal|partner|sponsor|sign|brand|campaign|ambassador|collab", re.I)

_AMOUNT = re.compile(r"\$\s?(\d[\d,]*(?:\.\d+)?)\s?(billion|bn|b|million|mil|mm|m|thousand|k)?(?![A-Za-z])", re.I)
_SCALE = {"billion": 1e9, "bn": 1e9, "b": 1e9, "million": 1e6, "mil": 1e6, "mm": 1e6, "m": 1e6, "thousand": 1e3, "k": 1e3}


def _norm(text: str) -> str:
    return html.unescape(text or "").replace("’", "'").replace("‘", "'")


@functools.lru_cache(maxsize=None)
def _word_re(word: str):
    return re.compile(r"(?<![a-z0-9])" + re.escape(word) + r"s?(?![a-z0-9])")


@functools.lru_cache(maxsize=None)
def _name_re(name: str):
    return re.compile(r"(?<![A-Za-z0-9])" + re.escape(name) + r"(?:'s)?(?![A-Za-z0-9])")


def _has(h: str, word: str) -> bool:
    # compiled once and kept: with hundreds of words and names, compiling per headline was very slow
    return _word_re(word).search(h) is not None


def amounts(headline: str) -> list[float]:
    """Dollar figures printed in the headline, largest first. '$750M' -> 750000000."""
    out = []
    for num, unit in _AMOUNT.findall(_norm(headline)):
        try:
            out.append(float(num.replace(",", "")) * _SCALE.get((unit or "").lower(), 1))
        except ValueError:
            continue
    return sorted(out, reverse=True)


def leagues_in(headline: str) -> list[str]:
    h = _norm(headline).lower()
    return [name for name, words in LEAGUES.items() if any(_has(h, w) for w in words)]


def is_womens_sports(headline: str) -> bool:
    """True when the headline itself says it is about women's sports (a league name or a clear phrase)."""
    h = _norm(headline).lower()
    return bool(leagues_in(headline)) or any(w in h for w in WOMENS_WORDS)


def is_macro(headline: str) -> bool:
    h = _norm(headline).lower()
    return any(_has(h, w) for words in TAGS["Macro"].values() for w in words)


def tag_headline(headline: str, brand_industries: list[str] = ()) -> list[tuple[str, str]]:
    """[(group, tag), ...] for a headline. `brand_industries` are the RISE industries of the brands named in it."""
    h = _norm(headline).lower().replace("chief revenue officer", "")
    found: list[tuple[str, str]] = []
    for group, tags in TAGS.items():
        for tag, words in tags.items():
            if any(_has(h, w) for w in words):
                found.append((group, tag))
    for ind in brand_industries:
        t = INDUSTRY_TAG.get(ind)
        if t and ("Brands by industry", t) not in found:
            found.append(("Brands by industry", t))
    return found


class Names:
    """The teams, athletes and brands already in RISE, ready to be spotted in a headline."""

    def __init__(self, teams: pd.DataFrame, athletes: pd.DataFrame, deals: pd.DataFrame, athlete_deals: pd.DataFrame,
                 extra_brands: list[str] = ()):
        self.team_alias: dict[str, str] = {}      # text to look for -> team name
        self.team_id: dict[str, str] = {}
        for _, t in teams.iterrows():
            name = t["name"]
            self.team_id[name] = t["id"]
            self.team_alias[name] = name
            nick = name.split()[-1]
            if nick and nick not in self.team_alias:
                self.team_alias[nick] = name
        self.athlete_id = {a["name"]: a["id"] for _, a in athletes.iterrows() if isinstance(a["name"], str)}
        self.brand_industry: dict[str, str] = {}
        self.brand_full: dict[str, str] = {}      # short brand name -> the partner name used in the deals table
        for df, col in ((deals, "partner"), (athlete_deals, "brand")):
            if df is None or df.empty:
                continue
            for _, d in df.iterrows():
                full = d[col]
                if not isinstance(full, str) or not full.strip():
                    continue
                short = re.sub(r"\s*\(.*?\)", "", full).strip()
                short = re.sub(r"^The\s+", "", short)
                if len(short) >= 3:
                    self.brand_full.setdefault(short, full)
                    if isinstance(d.get("industry"), str):
                        self.brand_industry.setdefault(short, d["industry"])
        for b in extra_brands:
            if isinstance(b, str) and len(b.strip()) >= 3:
                self.brand_full.setdefault(b.strip(), b.strip())

    @staticmethod
    def _in(headline: str, name: str) -> bool:
        return _name_re(name).search(headline) is not None

    def find(self, headline: str) -> dict:
        h = _norm(headline)
        context = bool(leagues_in(h))
        teams = []
        for alias, name in self.team_alias.items():
            if alias in AMBIGUOUS_TEAMS and not context:
                continue
            if self._in(h, alias) and name not in teams:
                teams.append(name)
        athletes = [a for a in self.athlete_id if self._in(h, a)]
        brands = []
        for b in self.brand_full:
            if b in AMBIGUOUS_BRANDS and not _DEAL_HINT.search(h):
                continue
            if not self._in(h, b):
                continue
            if any(b.replace("'s", "") in a for a in athletes):          # "Reese's" inside "Angel Reese's"
                continue
            if re.search(re.escape(b) + r" (Arena|Center|Centre|Field|Stadium|Park|Pavilion)", h):   # a venue, not a deal
                continue
            brands.append(b)
        # drop a brand that is only part of a longer one found in the same headline ("Nike" inside "Nike Basketball")
        brands = [b for b in brands if not any(b != o and b in o for o in brands)]
        return {"teams": teams, "athletes": athletes, "brands": brands, "leagues": leagues_in(h)}


# The note explains why a tag matters to someone following the money. First matching tag wins.
WHY = [
    ("team sale", "A sale sets a real market price for a team. Compare it with the published valuations."),
    ("expansion fee", "An expansion fee is the entry price for a new team, and it resets what existing teams are worth."),
    ("private equity", "Institutional money entering the sport is a sign that investors see durable returns."),
    ("SPAC", "A public listing would put audited numbers in the open for the first time."),
    ("funding round", "New funding shows what investors will pay for growth in women's sports right now."),
    ("valuation", "A new valuation is a fresh data point on what the market thinks a team or league is worth."),
    ("investor stake", "A stake changing hands shows who is buying in and at what price."),
    ("media rights", "Media rights are the largest and most predictable revenue line for a league."),
    ("naming rights", "Naming rights are long, fixed-price deals, so they are a clean benchmark for local sponsor demand."),
    ("TV ratings", "Audience size drives the price of the next media and sponsorship deals."),
    ("streaming", "Streaming reach shows where the audience is moving, which shapes the next rights deal."),
    ("CBA and labor", "Labor terms set player costs and decide whether games are played. Both move team value."),
    ("expansion", "Expansion shows how much demand there is for new teams and in which cities."),
    ("new league", "A new league is new inventory for sponsors and a test of how deep demand really is."),
    ("sponsorship", "A new sponsor shows which industries are spending and who is still missing."),
    ("revenue", "Revenue figures are rare in women's sports, so each one is a benchmark."),
    ("attendance", "Attendance is the most direct sign of local demand, and it feeds ticket and sponsor pricing."),
    ("ticketing", "Ticket demand and pricing show how much fans will actually pay."),
    ("NIL", "NIL deals show how brands value athletes before they turn pro."),
    ("endorsement", "An endorsement shows which athletes brands believe can move product."),
    ("contract", "Contracts set the cost side of a team and signal how fast salaries are rising."),
    ("transfer", "Transfer fees put a market price on players."),
    ("Title IX", "Title IX decisions change how much schools must spend on women's sports."),
    ("legislation", "Legal and policy changes can shift costs, revenue sharing and who is allowed to invest."),
    ("broadcast deal", "More broadcast windows mean more reach for sponsors."),
    ("rule change", "Rule changes can alter costs and competitive balance."),
    ("betting and prediction markets", "Betting interest brings a new class of sponsor and a new way to measure fan attention."),
    ("ad market", "The ad market sets how much brands have to spend on sports."),
    ("consumer spending", "Consumer spending drives ticket, merchandise and sponsor budgets."),
    ("economy", "The wider economy affects sponsor budgets and investor appetite."),
    ("social growth", "Follower growth is an early sign of commercial pull."),
    ("viral moment", "Viral moments bring attention that sponsors pay for."),
    ("injury", "A star's availability affects ratings, tickets and sponsor exposure."),
    ("trade", "Player movement shifts where fan attention and sponsor value sit."),
    ("retirement", "A star leaving changes a team's draw and frees up sponsor attention."),
]


def _usd(v: float) -> str:
    if v >= 1e9:
        return f"${v / 1e9:.2f}".rstrip("0").rstrip(".") + "B"
    if v >= 1e6:
        return f"${v / 1e6:.1f}".rstrip("0").rstrip(".") + "M"
    if v >= 1e3:
        return f"${v / 1e3:.0f}K"
    return f"${v:,.0f}"


def why_it_matters(tags: list[tuple[str, str]], amount: float = None) -> str:
    names = {t for _, t in tags}
    for tag, text in WHY:
        if tag in names:
            return (f"{_usd(amount)} in the headline. " if amount else "") + text
    return ""


def is_business(tags: list[tuple[str, str]]) -> bool:
    for group, tag in tags:
        if group in ("Deals and money", "Ownership and capital", "Leagues and policy", "Macro"):
            return True
        if group == "Athletes" and tag in MONEY_ATHLETE_TAGS:
            return True
        if group == "Media and audience" and tag in ("TV ratings", "streaming"):
            return True
        if group == "Brands by industry" and tag != "betting and prediction markets":
            return True
    return False


def _split(text) -> list[str]:
    return [p.strip() for p in str(text).split(";") if p.strip()] if isinstance(text, str) else []


def enrich(news: pd.DataFrame, names: Names, deals: pd.DataFrame = None, athlete_deals: pd.DataFrame = None) -> pd.DataFrame:
    """Add the tape columns to the news table.

    New columns: tags (list of 'Group: tag'), groups, teams, athletes, brands, leagues (lists), amount_usd,
    amount_from ('headline' or 'entered by hand'), why, why_auto (True when the note was written by rule),
    business (bool), deal_ids (related deals already in RISE).
    Hand-entered columns in the data (tags, companies, amount_usd, why_it_matters) win over the automatic reading.
    """
    out = news.copy()
    team_deals: dict[tuple[str, str], list[str]] = {}
    ath_deals: dict[tuple[str, str], list[str]] = {}
    if deals is not None and not deals.empty:
        for _, d in deals.iterrows():
            team_deals.setdefault((d["partner"], d["team_id"] if isinstance(d["team_id"], str) else ""), []).append(d["id"])
    if athlete_deals is not None and not athlete_deals.empty:
        for _, d in athlete_deals.iterrows():
            ath_deals.setdefault((d["brand"], d["athlete_id"]), []).append(d["id"])

    rows = []
    for _, n in out.iterrows():
        head = n["headline"] if isinstance(n["headline"], str) else ""
        ent = names.find(head)
        hand_companies = _split(n.get("companies"))
        brands = hand_companies or ent["brands"]
        tags = tag_headline(head, [names.brand_industry.get(b, "") for b in brands])
        hand_tags = [tuple(p.strip() for p in t.split(":", 1)) for t in _split(n.get("tags")) if ":" in t]
        hand_tags = [t for t in hand_tags if t[0] in TAGS]
        if hand_tags:
            tags = hand_tags
        hand_amt = pd.to_numeric(n.get("amount_usd"), errors="coerce")
        found = amounts(head)
        amount = float(hand_amt) if pd.notna(hand_amt) else (found[0] if found else None)
        hand_why = n.get("why_it_matters") if isinstance(n.get("why_it_matters"), str) and n.get("why_it_matters").strip() else ""
        ids: list[str] = []
        for b in brands:
            full = names.brand_full.get(b, b)
            for t in ent["teams"]:
                ids += team_deals.get((full, names.team_id.get(t, "")), [])
            for a in ent["athletes"]:
                ids += ath_deals.get((full, names.athlete_id.get(a, "")), [])
            if not ent["teams"] and not ent["athletes"] and "WNBA" in ent["leagues"]:
                ids += team_deals.get((full, ""), [])
        rows.append({
            "tags": [f"{g}: {t}" for g, t in tags], "groups": sorted({g for g, _ in tags}, key=GROUPS.index),
            "teams": ent["teams"], "athletes": ent["athletes"], "brands": brands, "leagues": ent["leagues"],
            "amount": amount, "amount_from": ("entered by hand" if pd.notna(hand_amt) else "headline") if amount else "",
            "why": hand_why or why_it_matters(tags, amount), "why_auto": not hand_why,
            "business": is_business(tags), "deal_ids": sorted(set(ids)),
        })
    extra = pd.DataFrame(rows, index=out.index)
    for c in extra.columns:
        out[c] = extra[c]
    return out


def money_moves(tape: pd.DataFrame, today, days: int = 7, floor: float = 100_000) -> pd.DataFrame:
    """Business items from the last `days` days that print a dollar figure of at least `floor`, biggest first."""
    if tape.empty:
        return tape
    since = (pd.Timestamp(today) - pd.Timedelta(days=days)).date().isoformat()
    m = tape[(tape["date"] >= since) & tape["business"] & (tape["amount"].fillna(0) >= floor)]
    # betting tips ("turns $1 into $10k") are not money moves
    m = m[~m["tags"].map(lambda ts: any(t.endswith("betting and prediction markets") for t in ts)
                         and not any(t.startswith(("Deals and money", "Ownership and capital")) for t in ts))]
    m = m.sort_values(["amount", "date"], ascending=[False, True])
    # several outlets often carry the same story: keep one line per (figure, who)
    key = m["amount"].astype(str) + "|" + m["teams"].map(lambda x: ",".join(x)) + "|" + m["leagues"].map(lambda x: ",".join(x))
    m = m.assign(also=key.map(key.value_counts()) - 1)
    return m[~key.duplicated()]
