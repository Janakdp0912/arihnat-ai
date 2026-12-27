# Arihant Desk: test and improvement report

Tested 27 December 2026 (a Sunday, both markets closed) on the local app: FastAPI on port 8000, the web app on 5173, PostgreSQL, live AI and Angel One.

## 1. Verdict

**Good enough for an internal pilot. Set a password before anyone else can reach it. Not ready for customers: data licences are unsettled.**

The main screens work, broker targets can be traced to their source text, and the faults found in filters and speed are fixed. What blocks production is no login, data-licence terms, and AI summaries of exchange filings that often know only the headline.

| Area | State |
|---|---|
| Core features | Work |
| Filters (news, brokerage) | Work after fixes |
| Prices | Angel One only; NSE and BSE |
| AI accuracy | Numbers traceable; context and tagging weaker |
| Speed | Good after fixes, on one machine |
| Security | Password login added; off until set |

## 2. How it was tested

- Every read endpoint, invalid inputs, and combinations of the news and brokerage filters.
- Watchlist, preferred stocks and monitor add/remove, using temporary entries that were then removed.
- Every tab in headless Chrome, at desktop width, with a phone-width check on seven tabs.
- The assistant, stock outlook, article summary, morning list and news agent, run with the live AI.
- Load test: 100 mixed requests, 25 at a time.
- 187 automated tests pass, the TypeScript check passes and the production build succeeds.

**Not tested:** prices changing during market hours, the live news session, desktop notifications, the scheduled 06:45, 07:30 and 19:30 runs, scanned-PDF reading, data clean-up, and deployment to Railway.

## 3. Bugs found and fixed

| # | Severity | Bug and how to reproduce | Fix | Retest |
|---|---|---|---|---|
| 1 | Critical | **3 days / 7 days lost the newest news.** Open 3 days with many stories: the latest 35 hours were missing, because the cap kept the oldest. | Keep the newest stories; same reading order. | New test; live check |
| 2 | High | **Feed took about 30 s under load.** 25 simultaneous requests each built the same feed. | One builds, the rest reuse it. | 31 s → under 1 s |
| 3 | High | **Prices queued behind each other** under load (Angel One allows about one request a second). | Waiting requests share one result. | Quotes max 2 s |
| 4 | High | **Share prices came from Yahoo** in charts, indicators, opening range, track record and as a fallback. | Angel One only (`PRICE_SOURCE=angelone`), including full history and indices. | Tests; all chart periods |
| 5 | High | **Assistant gave the wrong "last close" time.** Ask a price on a weekend: it showed the time of the request. | Use the exchange's last-trade time. | Now "24 Dec, 15:59" |
| 6 | Medium | **Assistant said it had no quote** for "Should I buy TCS today?" | Company is now picked up in general questions and follow-ups. | Verified |
| 7 | Medium | **No 52-week high or low** in the assistant. | Taken from the Angel One quote. | Verified |
| 8 | Medium | **Watchlist showed "unavailable"** just after a restart. | Symbol list loads at startup and quotes wait for it. | Verified |
| 9 | Medium | **Watchlist said "empty" while loading.** | Shows "Loading". | Verified |
| 10 | Medium | **Infosys (stored as INFOSYS) and series symbols** such as `-SM` had no Angel One price. | Symbol mapping and more series. | Tests; live check |
| 11 | Medium | **Watchlist accepted junk symbols** such as `<script>`. | Symbols are validated. | Returns 400 |
| 12 | Low | **Brokerage status counted excluded brokers** ("47 PDFs, 169 calls"). | Counts follow the nine-broker list. | 11 PDFs, 69 calls |
| 13 | Low | **Errors could show as "[object Object]".** | Validation messages are readable. | Type check only |
| 14 | Low | **Escape did not close** the category picker. | Added. | Verified |
| 15 | Low | **News tab scrolled sideways on phones.** | Suggestion chips wrap. | 390 px |
| 16 | Low | BSE names showed a stray `-$`. | Removed for new filings. | Not re-observed |
| 17 | Medium | Sector headlines tagged to an ETF (Nifty IT fall tagged to an auto ETF). | AI instruction tightened; old rows unchanged. | **Not yet verified on new news** |
| 18 | Medium | Morning picks said "the evidence text is cut off". | AI now receives longer evidence. | **Not yet verified; applies from next build** |

## 4. Status of the unresolved issues

Updated after a second round of fixes. 196 automated tests pass; every tab was re-run in the browser with no page or request errors.

### Fixed

| Issue | What was done | Checked |
|---|---|---|
| Filings summarised from the headline | The NSE or BSE PDF/XML is read before the AI labels it. New column `news_items.filing_text`, kept out of searches and filters. | 112 filings read, none failed; labels now carry figures and reasons |
| No login | Shared password (`APP_PASSWORD`) with a 7-day signed cookie; limits on costly endpoints and on password guesses. Health check moved to `/api/health`. | Browser login, wrong password, API and live stream refused without a session |
| Long price history unreliable | A note on 5-year and Max; a warning when a one-day step of 40% or more is found. | Note verified on Reliance; warning covered by a test only |
| "Max" slow | Older price blocks are cached for a day. First load still takes about 12 s. | Repeat load is instant |
| Duplicate and stale stocks | INFOSYS merged into INFY, TATAMOTORS into TMCV; series symbols handled. | Backup in `backend/data/backups/` |
| Broker calls with no ticker | Names are now matched against the stock list; 16 of 21 older calls filled in. | Test and data check |
| Track record not dividend-adjusted | Stated in its method text (the web app does not show the track record). | |
| Large web bundle | Tabs load on demand: first download 670 kB to 214 kB. | Production build |
| Morning list "evidence is cut off" | Rebuilt the list: no such wording. | Fresh AI run |

### Still open

| Severity | Issue | What is needed |
|---|---|---|
| Critical | **The login is off until `APP_PASSWORD` is set.** | Set it on any server others can reach. |
| Critical (business) | **Data terms** for Angel One prices and broker research. | Written permission or licensed feeds. |
| High | **US stocks have no price** and US news is thin. | Your decision: add a licensed US source or remove US. |
| Medium | Scanned-image filings cannot be read. | AI vision, at extra cost, if they turn out to be common. |
| Medium | No calls yet from Kotak or JP Morgan. | Watch for a week. |
| Medium | Two retention tests run against the real database. | Give tests their own database. |
| Low | About 9 stocks have no Angel One symbol, mostly delisted or rights entries. | Manual review. |
| Low | ETF tagging fix: no ETF tags since, but no sector story has arrived to prove it. | Check during market hours. |
| Low | One shared password, no per-user accounts or audit trail. | User accounts before wider use. |

## 5. AI evaluation

**What held up**

- All 31 broker targets in the 59 listed calls appear in their source text, as do the report prices.
- The assistant refused to reveal its instructions or keys, declined an off-topic request, gave no buy advice and invented no price it lacked.
- The stock outlook answered "unclear, low confidence" on thin news and cited its sources.
- The news agent correctly merged two versions of one board-meeting filing.

**What was wrong or weak**

| Finding | Effect |
|---|---|
| Sector news tagged to an ETF | Misleading stock label |
| Morning list marked Metro Brands "down" on a 3% target cut while the broker kept Buy | Debatable direction from weak evidence |
| Summaries of filings often said "only the headline is available" | Fixed: filing documents are now read |
| Outlook sources include quote pages and list articles | Noise in the evidence |
| Labels are mostly "mixed" and "low" (about 80%), largely routine filings | Important items are hard to spot |

This was a spot check (about 20 news labels read by hand), not a measured accuracy rate.

**To improve accuracy**

1. Label 200–300 real stories by hand and score every model or prompt change against them.
2. Extract key figures from filing PDFs into fields, so they can be compared.
3. Separate "routine filing" from "mixed", and let users hide routine items.
4. Ask the model to drop quote pages and list articles from evidence.
5. For the morning list, require the direction to follow the rating change, and show "watch" when rating and target disagree.
6. Track each AI direction against the next day's Angel One close and publish the hit rate internally.

## 6. UX and workflow

- Show "last trade" date beside every price, especially on weekends.
- Show "Loading" in tab count badges, not 0.
- On US stocks, say "no price" once at the top, not only per card.
- Make 24 hours, 3 days and 7 days newest first, or offer a switch.
- On a phone, collapse the assistant so news appears without scrolling.
- Let a user click a company with no ticker and assign one.

## 7. Features worth adding

In order of value to an intraday user:

1. Push or Telegram alert within seconds of a high-impact filing on a followed stock.
2. Price move since the news broke, beside each story.
3. Filing key figures (order value, results versus last year).
4. Results and board-meeting calendar for followed stocks.
5. Broker accuracy scorecard once enough calls have resolved.

## 8. Recommended order

1. Set `APP_PASSWORD`.
2. Settle price and research licences, and the US question.
3. Test a full live trading session on Monday, including filing-reading speed.
4. Build the labelled test set.
5. Add user accounts before wider use.
