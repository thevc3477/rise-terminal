# transactions.csv: research notes (as of 2026-12-02)

37 rows. Labels: 13 Confirmed, 20 Reported, 4 Rumor. Status: 28 completed, 5 fell through, 2 agreed/pending approval, 2 in talks.

## How quotes were checked

- 27 rows: the quote was matched by script against the live page text (exact match after normalising curly quotes and spacing).
- 8 rows cite Front Office Sports. Those pages were opened and read, but the quotes were not script-checked, because `staging/feed_terms.csv` records that FOS terms forbid automated collection. The Sparks quote (TX-LAS-2026-1) was matched once against the page text. **Re-check the other seven FOS quotes by hand before publishing**: TX-WAS-2023-1, TX-POR-2023-1, TX-NYL-2024-1, TX-DAL-2024-1, TX-CON-2025-2, -3, -4.
- 2 rows (TX-SEA-2023-1 MyNorthwest, TX-CON-2026-1 Tribal Business News): page opened through the fetch tool, which returned the quoted text, but the site blocked the script check. Re-check by hand.
- No wnba.com, nba.com, espn.com, team sites or Wikipedia were opened or cited. Sportico pages redirect to a paid bot gateway, so Sportico figures are cited through outlets that relay them (Yahoo syndication, Field Level Media, Just Women's Sports, FOS).

## Conflicts between outlets

1. **Los Angeles Sparks price: $750M vs $705M.** Sportico broke the story on 2026-11-19 at $750M (its own social post said $750M). Front Office Sports the same day had three sources at $750M, an $800M initial ask and a $720M opening offer. The Sportico article's headline as now indexed reads "Near Record $705 Million Sale" (search result title only; page not opened), and a 2026-11-25 newsletter says Sportico corrected $750M to $705M. The row carries $750M because that is the figure on the page opened. Treat the price as unsettled.
2. **Sparks asking price.** Bloomberg (2026-10-23): "more than $700 million" for the team plus practice facility. FOS: initial demand $800M.
3. **Portland fee: $125M vs lower.** AP: "They paid $125 million for the franchise." FOS is described in search results as saying $125M included the fee and a practice facility, and Sportico as reporting a $75M fee. Neither of those two pages was opened. The row uses AP's $125M; it may not be a pure expansion fee.
4. **Toronto: $50M fee vs $115M commitment.** Sportico's source: $115M total including a $50M fee. Row uses $50M as the fee.
5. **Seattle Storm 2023: $151M vs $130M, 15 vs 12 investors.** Most outlets: 15 investors, $151M. An AP piece (seen in search results only) says value was set at $130M after 15 investors put in $21M, which would make $151M post-money, but no opened page says so, so `valuation_basis` is "not stated" and price is blank. Fast Company (search result) says 12 investors.
6. **Connecticut Sun 2026 price attribution.** Tribal Business News: $300M "according to the tribal enterprise and published reports", and Mohegan's release gives $150M at closing with the rest by 2026-12-31. NBC Connecticut (2026-03-30) attributes $300M to AP only, and CT Mirror to "early reports". Labelled Confirmed on the strength of the seller's release; downgrade to Reported if the release itself turns out not to state the total.
7. **Connecticut Sun 2025 bids.** Pagliuca: $325M (AP source; FOS says "agreed ... in July"). Lasry: "over $300 million" (Hartford Courant, via search result) vs "matched the $325 million" (CT Insider via FOS).
8. **Phoenix 2023.** $4B valuation and 57% for $2.28B are for Suns and Mercury combined, from unnamed sources. No Mercury-only figure exists.
9. **BSE Global 2024 (Liberty parent).** Sportico: 15% at $6B, "roughly $900 million". Search results also show $688M and a $5.8B valuation from other outlets (not opened). Price left blank.
10. **Monumental 2023 (Mystics parent).** FOS: "around $4 billion"; Sportico: $4.05B. Row carries 4,000,000,000.
11. **Liberty 2025 valuation basis.** A Field Level Media piece (search result) calls $450M "post-money"; the page cited does not, so the row says "not stated".

## Uncertain or not fully verified

- **Marc Stad / Lynx (TX-MIN-2026-1).** Agreement announced 2026-08-21, NBA vote expected 15-16 Sept 2026. Three searches found no report of the vote or closing. Status left at "agreed, pending approval"; this is probably stale and needs a manual check.
- **Sun closing.** Board approval is confirmed (pr.nba.com, 2026-05-13). Closing and the final payment due 2026-12-31 were not checked. FOS on 2026-11-19 refers to the team as already relocated and renamed the Comets.
- **Status "completed" on investor-joins rows** (Wade, Serena Williams, Koch, QIA 2023, Liberty 2025, Cleveland investors): the source announces the investment, but league approval was pending at the time and was not separately verified.
- **Expansion fee labels.** GSV, Toronto, Portland, Cleveland, Detroit and Philadelphia awards are all league-confirmed, but no league release states a fee, so all six are Reported.
- **Chicago Sky 2023 and Dallas Wings 2024** are close to Confirmed (team executives spoke on record around the numbers) but neither is quoted confirming the terms, so both are Reported.
- **Seller on TX-SEA-2023-1** is inferred as the ownership company; the source says only that Force 10 Hoops keeps control.
- **TX-LVA-2023-1** source page shows no publication date; the 2023-10-02 date comes from "On Monday" plus other outlets' dating.
- **Combined NBA/WNBA deals** (Phoenix, Minnesota x2, BSE, Monumental x2) carry enterprise figures. Do not display them as WNBA team valuations.

## Looked for, could not source (gaps)

- **Indiana Fever:** no Fever-specific transaction found. Herb Simon's sale of a further 15% of the Pacers to Steven Rales (Nov 2023, $3.47B per Sportico) is not included because the page opened does not mention the Fever.
- **Dallas Wings 2025 stake:** nothing found beyond the August 2024 1% sale.
- **Washington Mystics:** no Mystics-only deal; only the two Monumental parent-level rows.
- **Las Vegas Aces, Atlanta Dream, Golden State Valkyries, Phoenix Mercury:** no stake sales found for 2024-2026. A 2023 report that Mat Ishbia was fielding minority-investor interest concerned the Suns and did not clearly include the Mercury.
- **Chicago Sky after 2023:** only a minority-partner lawsuit against Michael Alter surfaced (not a transaction; not researched further).
- **Minnesota 2021:** the original Lore/Rodriguez agreement (April 2021) and their July 2021 approval as limited partners are folded into TX-MIN-2025-1; no separate row.
- **Sun, Dec 2025:** FOS report that Rockets ownership was in talks (no price) is folded into TX-CON-2026-1.
- **Sparks, Oct 2026:** Bloomberg's "seeking to sell" report has no buyer, so no row. A third reported bidder, Swish Partners, has no row either.
- **Toronto Tempo investors without an allowed source:** Kyle Lowry and Ayahna Cornish-Lowry (2026-07-07), Reetu Gupta (Nov 2025), Lilly Singh, Sukhinder Singh Cassidy. Only league or team pages were found.
- **Detroit and Philadelphia investor additions; Portland Fire minority investors:** not found.
- **Bobby Wagner valuation ($325M "according to the Storm"):** Bloomberg headline only; page not opened, so not entered.
- **Deal prices never disclosed:** Liberty 2019, Dream 2021, Aces 2017 and 2021, and every athlete or celebrity investment.
- **2015-2016:** no qualifying transactions found. The Tulsa-to-Dallas move was not tied to a sale.
