# Feed terms review: caveats

Checked 2026-12-02. Companion to `feed_terms.csv` (63 rows). This is a plain-language reading of published terms, not legal advice.

## Result in one paragraph

Only eight rows pass as `allowed`, and all eight are U.S. government sources. No news publisher, league press site or press wire in the list has terms that clearly permit automated headline collection by a business. Fifteen are limited to personal or non-commercial use, eighteen prohibit automated access outright, and twenty-two could not be decided either because the site publishes no terms or because the terms page could not be opened.

## How verdicts were assigned

- `allowed`: the publisher's own page says the material may be reused, or it is an official government feed with a published reuse or access policy.
- `personal_only`: the terms limit use (of the site, or of RSS specifically) to personal or non-commercial use. This includes sites whose RSS clause permits display with attribution but whose umbrella terms say non-commercial only.
- `forbidden`: the terms prohibit robots, spiders, scraping or automated access with no RSS exception. A site can be both forbidden and personal-only; the stricter label was used.
- `unclear`: no terms page exists, the terms are silent, or the terms page could not be opened. Nothing was guessed.
- `robots_allows` is the answer for generic crawlers (`User-agent: *`) on the feed path, using longest-match rules. `unknown` means robots.txt itself could not be fetched.
- Every quote in the CSV was checked by script to appear word for word in the page that was downloaded. `[...]` marks words left out between two verbatim pieces.

## Things that change what RISE polls today

- **Google News RSS** fails both tests: the feed's own copyright line restricts it to a personal feed reader, and robots.txt disallows `/rss/`. Stop polling it.
- **NBA Communications (pr.nba.com)** is a press-release site, but it links to the NBA.com Terms of Use, whose RSS ("Modular Content") clause bars use alongside commercial material. Marked `personal_only`. A written OK from NBA Communications would settle it.
- **thenexthoops.com** now redirects to The IX Sports feed. The two existing entries are one feed; poll it once.
- **sportspromedia.com** now redirects to `sportspro.com/feed/`.
- Of the twenty existing feeds, none came out `allowed`: seven are `forbidden` (Front Office Sports, Forbes, Boardroom, Her Hoop Stats/Substack, Swish Appeal, Yardbarker, NBC Sports), seven `personal_only` (NBA PR, Sportico, SportsPro, The Athletic, Yahoo, CBS Sports, Google News) and six `unclear` (Sports Media Watch, Awful Announcing, Just Women's Sports, The Next, The IX, On3).

## Borderline cases worth a permission email

These have an RSS clause that permits showing feed content unmodified with attribution and a link back, which is exactly what RISE does. They were still marked `personal_only` because the surrounding terms say non-commercial.

- TechCrunch (dedicated "RSS Terms of Use" page; the cleanest case)
- Yahoo Sports ("RSS Feeds" clause)
- PMC titles: Sportico, Variety, Deadline, The Hollywood Reporter ("Content Feeds" clause)
- BBC (explicitly says business use of RSS needs permission and possibly a fee)
- SportsPro and Just Women's Sports (internal business use is permitted; onward supply to customers needs written permission)

Press wires sell or arrange this routinely: PR Newswire (publisher feeds via Cision), Business Wire (arranged headline RSS feeds, see `businesswire.com/help/feed-options`), GlobeNewswire (`media@globenewswire.com`).

## Rules attached to the allowed government feeds

- **SEC EDGAR**: maximum 10 requests per second in total; every request must carry a declared User-Agent in the form `Company Name contact@domain`. Undeclared automated tools are blocked. robots.txt disallows `/cgi-bin` (where the Atom feeds live) for generic crawlers even though the SEC developer page documents those feeds; `data.sec.gov` has no such conflict. The full-text search endpoint on `efts.sec.gov` works but is not a documented API, so it is `unclear`.
- **BLS**: a generic browser User-Agent was refused (403); a named User-Agent with a contact email worked. Cite BLS.
- **Census**: no "excessive robot activity"; identify the owner in the User-Agent; use the hostname, not an IP.
- **BEA**: terms allow reuse, but `apps.bea.gov/robots.txt` disallows the feed path. The owner should decide which signal governs; the BEA API (free key) avoids the question.
- **Federal Register**: use only `/api/v1/`. Ordinary pages send automated clients to a CAPTCHA. No key needed.
- **GovInfo**: RSS needs no key; the API and bulk data need a free api.data.gov key.
- **Federal Reserve**: public domain; cite the Board.

## Could not be verified from this environment

Bot protection (HTTP 403, 401, 429 or a JavaScript challenge) blocked these. They are `unclear`, not judged.

- Terms page not opened: On3, Axios, AP News, CNBC (general licence wording), Business of Fashion, The Guardian main terms, Congress.gov, U.S. Department of Education, SBC Americas, Nielsen (page body is script-rendered).
- Feed not confirmed working: The Guardian women's sport RSS, Business of Fashion, U.S. Department of Education.
- Feed loaded only through a second fetching tool, not a plain HTTP client, so RISE's poller may be blocked: Axios, CNBC. GlobeNewswire and Business Wire needed full browser-style headers.
- Reuters' terms page returned 401; its verdict rests on the notice printed at the top of `reuters.com/robots.txt`.
- No terms page exists at all: Sports Media Watch, Awful Announcing (only a generic legal disclaimer), The IX / The Next, Digiday, Legal Sports Report, ESPN Press Room, GlobeNewswire.

## No feed exists

The GIST, AP News, Reuters, Congress.gov (API with key only), Deloitte. NBC Sports Pressbox and the old Business Wire URL return valid but empty feeds. There is no BBC all-women's-sport feed; women's football is the nearest.

## Not covered

- Image rights. A feed supplying an image URL is not a licence to display the image. Hotlinking the publisher's URL is lower risk than copying the file, but the terms reviewed here do not address it separately, apart from the BBC, which requires a metadata licence for business use of images.
- Morning Brew's own terms page (only Marketing Brew's was read; same company).
- Hard-rule sites were not fetched: wnba.com, stats.wnba.com, team sites, espn.com, Basketball-Reference, ticket sites.
