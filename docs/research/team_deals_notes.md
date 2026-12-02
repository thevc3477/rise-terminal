# Team-level WNBA sponsorship deals: research notes

As of 2026-12-02. Companion to `staging/team_deals.csv` (114 rows, 15 teams). Rows already in `data/deals.csv` (11 team rows) are not repeated.

## How to read the file

- **Sources.** No wnba.com, nba.com, team site, espn.com, basketball-reference or Wikipedia page was fetched or cited. Most team announcements are cited from OurSports Central (oursportscentral.com), which republishes team news releases verbatim and labels them "Source: <team> News Release". Others come from sponsor newsrooms, PR Newswire / CNW copies, local outlets and trade press.
- **Quotes.** 109 rows are "page opened". For 103 of them the quote was machine-checked as a verbatim substring of the fetched page (whitespace ignored). The other 6 cite the Blinkfire Analytics 2026 jersey sponsor list (see below).
- **"search snippet only" (5 rows).** The page blocked automated access, so the quote is the page headline as shown in search results: GSV CarMax, IND WOWO, LAS ORLY, PHX Sun Auto Tire & Service, SEA The Advocates. Open these by hand before publishing.
- **Blinkfire rows (6).** CHI Magellan, CHI UChicago Medicine, MIN Mayo Clinic, SEA Symetra, SEA Providence Swedish, WAS CarMax. It is also the 2026 status check cited in notes for IND Salesforce, LAS UCLA Health and WAS Vanda. Source: Blinkfire Analytics blog, 2026-05-20, a per-team list in the form "Jersey Patch: X / Front of Jersey: Y". The page was read through a fetch tool (direct download was rate limited), so the short label quotes were not machine-checked. All are labelled Reported. Blinkfire uses "Jersey Patch" for the shoulder badge and "Front of Jersey" for the marquee/abdomen position; both are filed under deal_type "Jersey patch".
- **Labels.** Confirmed = team or sponsor release, or an outlet relaying that announcement. Reported = outlet states it with no announcement located (13 rows).
- **value_usd is blank on every row.** No source gave an exact dollar figure for a team deal. Vague sizes ("seven-figure", "eight figure", "multi-million-dollar") are kept in the note only.
- **Shared deals.** Several rows are organization-wide rather than team-only: GSV Harvey and Google Gemini (with the Warriors); PHX Gray Media and Sun Auto (with the Suns); POR Kaiser, Nuna, Treasure AI, Nike, cllct, KPDX, Audacy (with the Thorns, via owner RAJ Sports); WAS bet365 and Vanda (Monumental); SEA/POR Xfinity (one Rivalry Series, one row per team).
- **Not sponsorships in the strict sense**, kept because they are announced commercial partners: CHI Ordr (payments tech), DAL MeiGray (memorabilia), IND Cedar Ridge (co-branded bourbon), POR cllct. Filter on the note if RISE wants sponsors only.
- **Old but apparently live deals.** IND Salesforce (2019), PHX Bally's (2021, 15-year term), LAS UCLA Health (2022), CON Post University (2022) pre-date or sit at the edge of the 2022-2026 window. Each note says so.

## Per-team completeness

| Team | Rows | Rating | Why |
|---|---|---|---|
| ATL | 3 | thin | Only Emory, Lendistry and Gray Media found beyond the existing Albert row. Team is known to have more partners (AJC names AT&T, Coca-Cola, Georgia Power as sponsors) but no citable announcement was found. |
| CHI | 9 | partial | Good category spread, but both jersey rows rest on Blinkfire only, and Olay / Raising Cane's / Ford are 2023-24 deals with no renewal check. LaCroix and StubHub deals exist only on the team site. |
| CON | 7 | partial | Core partners covered. 2026 jersey patch position unclear (see below). Franchise is leaving Connecticut. |
| DAL | 5 | partial | Albert, GEICO, KFAA, MeiGray, Hairitage. No health system, bank, beverage or auto partner found. |
| GSV | 11 | good | All announced founding partners plus media and 2026 additions; with the 3 existing rows this is the fullest team. |
| IND | 11 | good | Jersey, bank, beverage, snack, betting, media covered. Arena naming (Gainbridge, 2021) and ticketing not included. |
| LVA | 7 | partial | Jersey, betting, media covered. No health, auto, beverage or casino-resort partner found in citable sources. |
| LAS | 7 | partial | Jersey, health, finance, media covered; ORLY is snippet only. |
| MIN | 4 | thin | Only 2026 announcements plus Mayo Clinic via Blinkfire. Long-standing partners (Target, U.S. Bank and others) had no citable announcement. |
| NYL | 10 | good | Both jersey positions, media and seven category partners. Fenty Beauty, Pinterest, JetBlue appear in arena coverage but with no deal announcement found. |
| PHX | 5 | partial | Jersey front, practice facility, media, betting. With the 2 existing rows the big assets are covered; smaller categories are missing. |
| POR | 13 | good | Expansion team, most partners announced in 2026. Alaska Airlines and Toyota rest on one KPTV sentence. |
| SEA | 9 | partial | Practice facility and media solid; both jersey rows rest on Blinkfire only. |
| TOR | 5 | partial | Four category partners plus Bell Media, on top of the existing Sephora and CIBC rows. Likely more partners not yet found. |
| WAS | 8 | thin | Jersey front (Vanda) is solid; the rest are a Blinkfire-only patch, a Reported betting deal, a venue-owner naming deal and three presenting sponsorships of single nights or schedules. |

## Deals that ended, were replaced, or were left out

- **ATL** Cash App: Official Financial Services Partner and jersey sponsor for the 2025 season only (newswire.com, 2025-05-07); replaced on the jersey by Albert in 2026. Starbucks: "Proud Supporting Partner" for 2025, no 2026 renewal found. CORE4 Athletic Complex: official practice facility for 2024 and 2025 only. Monarch Commerce (2026) is a retail operations vendor, not a sponsor.
- **CON** Walgreens: reported jersey patch sponsor for the 2025 season only (SportBusiness headline; page blocked). East Coast Metal Roofing and Xfinity: named for the 2025 season only. Post University was described in a 2023 team release as jersey patch sponsor through 2026 (search snippet, not re-opened); Blinkfire's 2026 list shows only Yale New Haven Health on the Sun jersey. The 2026 patch holder is therefore uncertain.
- **CON franchise status.** Search results (not opened) say the sale of the Sun was finalized in May 2026 (reported at $300M to Tilman Fertitta) and that 2026 was the last season in Connecticut before a move to Houston. Every CON row may lapse or change in 2027.
- **IND** bet365: Official Sportsbook Partner "for the 2025 season" only, no 2026 renewal found, so left out. Ticketmaster renewal (December 2025) is only on the arena's own site. Chicken Salad Chick: "official sponsor" headline only, page blocked. Gainbridge Fieldhouse naming dates to 2021.
- **LVA** Ring: announced 2025-04-14 as "official jersey abdomen partner" (multi-year). IPSY was given the same abdomen position on 2026-04-08 and Blinkfire lists only Ally and IPSY for 2026. Ring left out; its status is unknown. MeiGray was a 2025-season program.
- **LAS** UCLA Health: SportsPro says Albert "replaces UCLA Health" as jersey patch sponsor (2025), yet Blinkfire still lists UCLA Health on the jersey front in 2026. Filed as Team sponsorship (official healthcare partner), not Jersey patch.
- **MIN** Victory+: named local streaming partner 2026-04-22, then ceased operations; the team moved its last local game to FOX 9+ (2026-09-15). Left out. Federated Insurance: reported as a jersey patch partner from 2024 (The IX; page rate limited); not on Blinkfire's May 2026 list and GEICO took the patch in September 2026. Whether Mayo Clinic remains on the jersey alongside GEICO is not confirmed.
- **NYL** Webull: lower jersey sponsor 2021-2024, replaced by Liberty Mutual (Sportico).
- **PHX** Hero Bread is the 2026 badge brand inside the existing Cleveland Avenue row, not a new deal. A team release (OurSports Central, 2026-03-31) confirms it: "the team's official jersey badge partner for the 2026 season", after Partake (2024) and Flipper's (2025). The existing row's "not independently verified" caveat can be lifted. Bell Bank was mentioned in a search summary only.
- **POR** Spirit Mountain Casino (described as exclusive casino partner, May 2026) and Brandlive appeared in search summaries only; no citable page located. Kiswe is the streaming technology vendor.
- **SEA** Angel of the Winds Casino Resort: an older exclusive casino deal; Snoqualmie Casino & Hotel was welcomed as an Official Partner in June 2025. Whether both run in parallel is unknown. Coinbase (2022) not checked for renewal.
- **WAS** GEICO was the long-time marquee partner before Vanda; a Washington Post headline points to a Robinhood jersey deal in June 2024. Neither was verified. CarMax as 2026 patch holder rests on Blinkfire alone.

## Other uncertainties

- NYL Barclays: the Barclays 2026 page is undated and repeats the 2024 announcement wording; start_date left blank.
- NYL Alipay+: source_date is the SI page metadata date (2025-12-20); the announcement itself was earlier in December 2025.
- IND WOWO: source_date (2026-05-04) comes from the search summary, not the page.
- LVA BetMGM: announced about 2025-05-27; the cited article is dated 2025-06-06, so start_date is blank.
- WAS CareFirst Arena: start_date 2025-02-06 is inferred from "On Thursday" in an article dated Friday 2025-02-07.
- LVA IPSY: a three-year term (2026-2028) is reported by Glossy but not stated in the release, so term is blank.
- "Tech" was used for Spotify, Waymo, Xfinity, Ordr, RCA, Harvey, Gemini, Treasure AI. Rakuten is filed under retail, TurboTax and health insurers under finance.
- Leads seen but not added for lack of a citable page: DICK'S Sporting Goods (Sky and Lynx retail partner renewal, 2025), Chicago Sky LaCroix and StubHub, Toronto Tempo practice facility at Exhibition Place (a City of Toronto project with no naming partner).
