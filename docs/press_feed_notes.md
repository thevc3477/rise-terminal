# Press-wire and newsroom feed terms: notes

Checked 2026-12-02. Companion to `press_feed_terms.csv` (50 rows, same columns as `docs/feed_terms.csv`). A plain-language reading of published terms, not legal advice.

## Result

Nothing came out `allowed`. Of 50 rows: 24 `unclear`, 18 `forbidden`, 8 `personal_only`. No press wire, league, broadcaster or sponsor brand publishes words that permit automated collection of its feed by a business. Eighteen feeds were confirmed working; none of them has terms that say yes.

## Method and limits

- One request per URL with the User-Agent `RISE-terms-review/0.1`, no contact details. Only news/press landing pages, robots.txt, the feed URL and terms pages were fetched. No crawling.
- A feed counts as existing only if the site advertises it (page head or a visible link) or a single standard platform URL returned items. "No feed advertised" does not prove none exists.
- Every `terms_quote` was checked by script to appear word for word in the downloaded page; `[...]` marks omitted words. The one exception is NCAA, carried over from the previous review.
- Verdict rules are the same as the previous review. Silence is `unclear`, never `allowed`. Where a site both limits use to personal and bans robots, the stricter `forbidden` is used.
- `robots_allows` is `n/a` where there is no feed to test.
- Not fetched at all (owner rule): wnba.com, nba.com, stats.wnba.com, team sites, espn.com. The WNBA/teams row is from general knowledge and should be treated as unverified. NCAA, ESPN Press Room and Deloitte rows are carried over, not re-fetched.

## Part A: press wires

- **PR Newswire**: unchanged, `personal_only` (and the same terms ban robots). The RSS page has no RSS licence; it points publishers to a separate programme and a free embeddable widget.
- **Business Wire**: unchanged, `forbidden`. The terms mention "retrieving RSS feeds" as a permitted use but bar storing/aggregating and any commercial activity without written consent; the feed host's robots.txt disallows `/rss/` except for named partners; the feed-options page is titled "Newsfeed Licensing Options".
- **GlobeNewswire**: still `unclear`, and worse in practice. Every URL returned 403 or timed out to a plainly identified client, so an honest poller is blocked. No RSS terms found.
- **Newswire.com**: feed works and robots.txt permits it, but the only terms are a customer contract that is silent on readers. `unclear`.
- **EIN Presswire**: `forbidden` (no automated access, no revenue-generating use); feeds sit behind a free account.
- **ACCESS Newswire / Accesswire**: robots.txt disallows `/rss`. **PRWeb**: pages returned 403/404; `unclear`.

## Part B: who hosts what

- Q4 investor platform (`/rss/pressrelease.aspx`): Visa, Mastercard, CarMax, P&G.
- Equisolve investor platform (`/news-events/press-releases/rss`): Nike, Coca-Cola.
- PR Newswire MediaRoom (`?pagetemplate=rss`): Ally.
- GlobeNewswire/Notified (`gcs-web.com`): DraftKings investor site (unreachable from here).
- Own CMS: Amazon News, Delta News Hub, Anheuser-Busch, NBCUniversal, Paramount/Skydance (Drupal `rss.xml`); Sephora Newsroom, Athletes Unlimited (WordPress `/feed/`); Wilson (Shopify blog Atom); Google (`blog.google/rss/`).
- No feed found: NWSL, PWHL, LPGA, WTA, Unrivaled, LOVB, USA Basketball, U.S. Soccer, Scripps/ION, about.nike.com, adidas, Under Armour, Puma, New Balance, PepsiCo/Gatorade, State Farm, AT&T, e.l.f., Unilever/Dove, Glossier, Mielle, Skims, FanDuel, DraftKings main site.
- Investor-site feeds carry financial and corporate releases; sponsorship news appears there only when the company treats it as material.

## Best borderline candidates

Working feed, robots.txt permits it, and no prohibition was found in words. Each still needs either an owner decision or a written OK.

1. **Google, The Keyword** (`blog.google/rss/`): terms forbid automated access only where robots.txt disallows it, and robots.txt does not disallow the feed. Closest to allowed, but no sentence grants reuse.
2. **Athletes Unlimited** (`auprosports.com/feed/`): no terms page at all.
3. **Anheuser-Busch newsroom** (`/rss.xml`, includes Michelob Ultra): terms page unreadable (age gate).
4. **Sephora Newsroom** (`/feed/`): terms page returned 403.
5. **Ally media room**, **Nike investor releases**, **CarMax investor releases**: no terms found or readable.
6. **Newswire.com**: terms silent.
7. **Visa** and **Mastercard** investor feeds work, but their corporate terms (if they apply) are personal-only and no-robots respectively.

## Could not be verified

- GlobeNewswire: everything blocked (403/timeout); robots.txt unread.
- Terms pages not read: Sephora (403), CarMax (403/script), Anheuser-Busch (script/age gate), Under Armour (script), U.S. Soccer (script), Ally (not found), Nike corporate terms (URL not found), adidas, New Balance, FanDuel, Skims, Glossier.
- Bot challenge instead of content: news.adidas.com, newbalance.newsmarket.com (HTTP 202), PRWeb RSS page, Accesswire pages (403).
- Investor HTML pages for Visa, Mastercard and CarMax returned 403 while their feeds returned 200, so the terms link in their footers was not seen.
- DraftKings investor site: proxy error (502), not reached.
- Business Wire feed URL itself was not re-fetched; its terms and feed-options pages were.
- NBCUniversal and Paramount/Skydance `rss.xml` are site-wide feeds, not press-only; NBCUniversal's included non-news pages.
