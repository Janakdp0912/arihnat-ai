# Arihant Desk — AI Stock News & Brokerage Signals

A working MVP with a **white-and-green theme by default** (dark theme toggle in the header):

0. **Today's briefing** — front-page cards with today's news count, 7-day count, new buys and
   downgrades, plus clickable headline and brokerage-call summaries.
1. **Stock news — unified feed** — stock news only; brokerage reports stay in the Brokerage desk. **Today**
   and **Live session** show every stored story in the window and hide the count selector;
   **24 hours / 3 days / 7 days** keep the **10 / 20 / 30 / 50 / 80 / 100** selector. **Today** and
   **Live session** read newest first;
   **24 hours**, 3 days and 7 days read from the earliest story in the window forward to the
   latest. **Today** starts at exchange-local
   midnight; **Live session** is the continuous category beside it and starts at the current (or most
   recent) market open, so it collects only the stories arriving in the running session. Search by
   stock, company, event or broker, and filter with the **+ Categories** picker beside the filter
   row: choose any of 142 event categories (buyback, OFS, dividend, bonus, split, merger, order,
   earnings, guidance, policy, promoter, litigation, macro, governance and more). Stories match when
    they hit **any** selected category, and selected chips are labels that can be cleared together.
    The time controls are displayed horizontally in one row. Each
   timestamp is stored as UTC and shown in its exchange's local time (**IST** for India, **ET** for US);
   with **All markets** every card keeps its own clock. News cards carry a **SEEN / UNSEEN** badge in the
   corner, based on whether you have opened that story. A **Live** control sits
   just left of the range buttons: it opens one **server-sent event stream**, so there is no refresh
   timer in the browser — the backend watches the public feeds and pushes a new story the moment it
   is published. India and US stream only while their own session is open, and **All markets**
   streams while either is open. The stream starts by itself when a session opens, pauses when it
   closes. Only the **Live session** window is blank while a market is closed; **Today** and the
   24-hour / 3-day / 7-day windows keep showing stored news. The live cycle runs every **3 minutes**
   while a session is open, and the news agent automatically writes summaries for the newest
   unsummarised stories (up to 2 per cycle) so they are ready when you open a card.
    India news draws from NSE filings and a broader mix including Reuters, CNBC TV18, Moneycontrol,
    Economic Times, Business Standard, Mint, Financial Express, The Hindu BusinessLine, NDTV Profit,
    Business Today, India Today, Zee Business and BQ Prime. Publisher diversity limits help prevent
    one source from filling the whole list. A **Browsing preference** bar above Stock News and
    Movement Watchlist lets you prioritize topics and approved public publishers; when an LLM is
    configured, it interprets that preference for a scoped public-news search. Without an LLM, it
    uses the text as a direct search phrase. Every news card also has a **Summary** action: one click shows a short, stock-focused brief with
   the catalyst, direction and estimated move chance, without waiting for price data.
1b. **Instant news (inside Stock news)** — Stock news has two inner views: **All stock news**
   and **⚡ Instant news · NSE + Nifty 50**, with a **▶ Run instant news** button. The instant view
   shows **every NSE announcement** plus Nifty 50 constituent stories, and rotates through batches
   of constituent names every 15 seconds, so filings and constituent stories surface quickly. In
   **All stock news**, exchange filings stay capped to the most important ones (material events
   first, routine notices dropped); the full filing stream lives in Instant news. A dated
   constituent snapshot lives in `backend/app/nifty50.py`; missing
   symbols are seeded into the ticker master automatically. API: add `universe=nifty50` to
   `/api/feed`, `/api/feed/stream` and `/api/feed/live`.

1c. **Morning brief** — a daily list of stocks more likely to move up or down, picked by AI
   from the **Brokerage** tab's research calls (real ratings and targets read from reports,
   last 7 days, India) and AI-read news (last 48 hours). Built at **07:30 IST on weekdays**
   (after the 06:45 Reports run) and on demand. Each card shows direction, AI-judged impact,
   brokerage/news counts and source-linked reasons. API: `GET /api/morning`, `POST /api/morning/build`,
   `GET /api/morning/history`.

2. **Stock detail view** — open any story for a short model-generated read, a real price chart
   with a 20-day moving average, volume bars, 1/7/30-day returns, RSI, volatility, 30-day range,
   catalyst mix, an **estimated move chance** (up vs any move), and a **Generate brief** button to
   regenerate the concise reasoning. Prices come from Yahoo Finance (no key); if unavailable, the
   UI says so rather than showing fake data.
3. **Movement Watchlist** — stocks found in news/corporate-action feeds (buybacks, OFS, deals,
   policy changes, earnings, guidance, orders, etc.), ordered by the model's reasoned judgment of
   which are most likely to move in the next 1–5 sessions, with an estimated **up-move chance**
   column. Each row opens an evidence drawer with the source articles and the reasoning. Above the
   ranking, **Priority companies · live movement** lets you search **any listed company in the world**
   (NSE/BSE, NYSE/NASDAQ, Tokyo, XETRA, …) and mark it priority, or tap the ☆ on a ranked stock.
   Priority rows show the live price, change, day range, volume and session state, refreshing from
   Yahoo every 30 seconds while the tab is open (data is provider-delayed). Marks are saved in the
   local database and survive restarts.
4. **Brokerage desk** — **Actions** and **Reports** views. Actions are daily calls from 30+ brokers
   (Motilal Oswal, HDFC Securities, Morgan Stanley, Goldman Sachs, J.P. Morgan, Jefferies, CLSA,
   Nuvama, UBS, Citi, …), filtered by **new/upgraded buys**, **downgrades to sell**, and **target
   changes**; changes are detected by comparing against previously stored calls. Report cards
   open a detail view with broker, market, date, the public summary and any rating calls
   extracted from that note, plus a best-effort extract of the public source page
   (`GET /api/reports/{id}/content`). A dedicated **brokerage deep agent** (default
   `gemini-4-hydrogen`, automatically falling back to `gemini-3.5-flash` when that
   model is overloaded) reads the report source and related coverage, removes
   duplicate commentary, then writes a plain-English brief with rating, tickers,
   sentiment, 3–5 key points and a one-line relevance note. Run it for one report
   from the report's detail view in the News feed (`POST /api/reports/{id}/agent-summary`).
   The **Brokerage** tab itself shows the Reports pipeline (`/api/research/*`): Indian
   brokers' PDFs and news-reported calls, read daily by AI.
   - Discovery: a daily web search of 21 broker sites (06:45 IST) plus the brokers' own
     research pages (Prabhudas Lilladher, Ventura, SMIFS) on every run, robots.txt respected.
   - Long reports: pages 1–6 in full, then later pages (up to 40) that name a rating or target.
     Scanned PDFs are rendered locally (`pdftoppm`) and transcribed by the fast model, marked
     "transcribed by AI" so figures are checked against the PDF.
   - Models: bulk reading uses `CLAUDE_MODEL_FAST`; the company-wide views use a stronger model,
     `AI_ANALYSIS_MODEL` (default `anthropic:claude-opus-5-5`), falling back to the fast model.
   - **Broker track record** (`GET /api/research/track-record`): each research call with a target
     is followed with daily closes; a target is hit when a close reaches it within 12 months.
     Updated after every run and at 16:30 IST on weekdays. Hit rates appear after 5 resolved calls.
   Reports are the
   last 7 days of priority-1 coverage from 14 preferred brokers (Motilal Oswal, HDFC Securities,
   J.P. Morgan, Goldman Sachs, Morgan Stanley, UBS, Jefferies, CLSA, Nomura, ICICI Securities, Kotak
   Securities, Nuvama, Axis Securities, Antique Stock Broking) plus foreign-broker roundups.
5. **History** — every stock story you open is recorded under **History → Viewed news**, with when it
   was last viewed and how many times, so any read can be reopened for its summary and linked stocks.
   There is no Generate button: the News tab always shows the live feed, which the server keeps fresh
   from the public feeds while a market is open.

Covers **India (NSE/BSE)** and **US (NYSE/NASDAQ)**.

---

## Quick start

### 0. Database (PostgreSQL)

Everything is stored in PostgreSQL. A PostgreSQL 16 server ships with the backend
(via the `pgserver` package), so no Homebrew or Docker install is needed:

```bash
cd backend
cp .env.example .env      # DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:5433/stocknews
.venv/bin/python -m app.pg_local start   # optional: the API also starts it on demand
```

The server keeps its data in `backend/data/pgdata` and listens on
`127.0.0.1:5433`. To copy an existing SQLite database across (ids are preserved
so saved batches and sessions keep working):

```bash
PYTHONPATH=. .venv/bin/python scripts/migrate_sqlite_to_postgres.py
```

To use a managed Postgres (Neon, Supabase, RDS, ...), set `DATABASE_URL` and
`PG_AUTOSTART=false`; no code changes are required.

### 1. Backend

```bash
cd backend
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env          # optional; app runs without an LLM key
uvicorn app.main:app --reload --port 8000 --timeout-graceful-shutdown 3
```

### 2. Frontend

```bash
cd frontend
npm install
npm run dev
```

Open **http://localhost:5173**. API docs are at **http://localhost:8000/docs**.

On first launch the PostgreSQL tables are created and reference data is seeded. The default view is **top 30
stock news items from today**. Brokerage reports and rating calls live in the separate **Brokerage
desk** section (never mixed into the stock news feed). The News tab streams the live feed
(`/api/feed/stream`). The scheduler refreshes the broader signal data daily at 07:30 UTC
by default (configurable in `.env`).

### Logs

Every API call, scheduled job, AI call and pipeline stage is logged to the console and to
`backend/logs/app.log` (rotating, 5 MB × 3). Watch it live with `tail -f backend/logs/app.log`.
Each line carries an id in `[...]`: the request id for API calls and `job:<name>` for scheduled
jobs, so `grep 5bc0ca backend/logs/app.log` shows everything one request did. AI lines show the
caller, model, tokens, cost and time; prompts, chat messages, article text and keys are never
logged. Set `LOG_LEVEL=DEBUG` for per-feed detail and idle job runs, and `LOG_FILE=0` for
console only.

### 3. Enable model-generated reasoning (recommended)

Without a key the app uses transparent keyword heuristics and labels every row `heuristic`.
To use the model for event classification, ranking rationale and brokerage extraction:

```bash
# backend/.env
LLM_API_KEY=sk-...
LLM_MODEL=gpt-4o-mini        # any LiteLLM-supported model id
LLM_ENABLED=true
```

Restart the backend. The status bar will show `Model reasoning · <model>`. Rankings already stored
stay heuristic until you run the pipeline again.

---

## How it works

| Stage | What happens |
| --- | --- |
| Ingest | RSS from NSE announcements, Economic Times, Google News (India + US event queries). Brokerage side uses Google News queries scoped to each broker plus public roundups. |
| Resolve | Company names/aliases → ticker using a seeded 100-name master with fuzzy fallback. Broker names are stripped from brokerage text so "Morgan Stanley upgrades X" does not resolve `MS`. |
| Classify | LLM (or keyword fallback) labels each item with an event type, materiality, direction and confidence. |
| Estimate | A transparent heuristic maps materiality, direction, confidence, recency and source diversity to a **move chance** and an **up-move chance**. These are labeled as estimates everywhere in the UI. |
| Rank | The model compares the stacked catalysts per stock, weighs recency and source diversity, and writes an ordered list with a written rationale. News with a higher estimated up-move chance sorts first. |
| Extract | LLM (or keyword fallback) turns brokerage notes into broker / ticker / action / old→new rating / target / thesis. |
| Detect change | Today's calls are compared with stored history to flag **new buys** and **downgrades to sell**. Duplicates across sources are kept but individually traceable. |

### Source registry

- `backend/app/sources.py` — all public feeds, one `Feed` per source. Adding a source is one line.
- `backend/app/tickers.py` — ticker master and entity resolution.
- `backend/app/heuristics.py` — deterministic fallback logic and rating vocabularies.
- `backend/app/llm.py` — LiteLLM wrapper; returns `None` on failure so the pipeline degrades gracefully.
- `backend/app/pipeline.py` — ingestion, classification, ranking, brokerage extraction, orchestration.
- `backend/app/analytics.py` — price history, indicators and the short reasoning brief for news detail.
- `backend/app/probability.py` — transparent move/up-move chance estimates and labels.
- `backend/app/market_session.py` — local India/US session calendar.
- `frontend/src/components/NewsDetailModal.tsx` — charts, metrics and brief generation UI.
- `backend/app/routes.py` — REST API.
- `frontend/src/` — React dashboard.

The daily job runs at **07:30 IST, Monday–Friday** (`Asia/Kolkata`) and includes the morning-list
build. If the app is opened after that time and the list is missing, it is built on startup.

**News retention.** Stored news is kept for **7 local market days** — today plus the six before it.
At **00:05 Asia/Kolkata** and **00:05 America/New_York** the cleanup deletes each market's older
stories together with their signals, seen markers and AI summaries, and removes dangling ids from
generation, ranking and morning records. Saved live-session headers keep their label, market,
opened/closed times and original count. The same cleanup runs once on startup so a backend that
was off at midnight catches up. Brokerage data is not affected. Configure with
`RETENTION_ENABLED` and `RETENTION_DAYS` in `backend/.env`.

### API

```
GET  /api/status                                  (includes India market open/label)
GET  /api/summary
GET  /api/feed?range=today|session|1d|3d|7d&limit=30&market=ALL&q=&keywords=Buyback,Earnings&universe=nifty50
GET  /api/feed/stream?range=today|session|1d|3d|7d&limit=30&market=ALL&q=&keywords=Buyback,Earnings   (SSE: pushes new stories as they publish)
POST /api/feed/live?range=today|session|1d|3d|7d&limit=30&market=ALL&q=&keywords=Buyback,Earnings   (manual refresh now)
GET  /api/news?range=today|session|1d|3d|7d&limit=30&market=ALL&q=&keywords=Buyback,Earnings
GET  /api/news/{id}/analytics
GET  /api/news/{id}/summary                        (short stock-focused brief)
POST /api/news/{id}/view                           (record in History → Viewed news)
GET  /api/history/viewed?market=ALL|INDIA|US      (viewed-news history)
GET  /api/reports/{id}
GET  /api/reports/{id}/content                     (readable text from the public source page)
GET  /api/reports/{id}/agent-summary               (cached agent brief, or available=false)
POST /api/reports/{id}/agent-summary?force=false   (run the brokerage deep agent)
GET  /api/agent/jobs?kind=&limit=50                (persisted agent jobs, newest first)
GET  /api/agent/costs?days=30                      (tokens and estimated spend by job kind)
GET  /api/maintenance/retention                    (dry run: what the 7-day cleanup would delete)
POST /api/maintenance/retention                    (run the cleanup now)
GET  /api/history/{id}
GET  /api/morning?market=ALL&date=YYYY-MM-DD      (daily movers from research calls + news)
POST /api/morning/build?market=ALL                (rebuild today's list)
GET  /api/morning/history?market=ALL&limit=14
GET  /api/movers?market=ALL&limit=15
GET  /api/movers/{ticker_id}
GET  /api/watchlist                                (priority companies)
GET  /api/watchlist/search?q=Reliance             (any world listing: EQUITY/ETF)
POST /api/watchlist                                (mark priority; dedupes by Yahoo symbol)
DELETE /api/watchlist/{id}
GET  /api/watchlist/quotes                         (live price/change for every priority company)
GET  /api/brokerage/sources
POST /api/jobs/run
POST /api/jobs/{ingest_news|ingest_brokerage|classify|rank|brokerage_actions}
```

---

### Monitor (news pop-ups)

The **Monitor** tab lets you follow up to 15 stocks. A background job runs every 3 minutes: it searches
fresh coverage for each followed stock, lets the AI label what it stored, then records one alert per new
story published in the last 48 hours. The page checks for alerts every 20 seconds and shows a pop-up
(top right, on any tab) with a **Read news** button that opens the story. Stories that were already stored
when you added a stock are not alerted, so adding a stock does not flood the screen. Alerts are marked
read when you open the story. **Desktop notifications** (turned on from the Monitor tab, with your browser's permission) show a system notification when a new alert arrives while the tab is in the background or unfocused; clicking it opens the story. The tab must stay open: closing it needs a push service, which this app does not have. API: `GET /api/monitor`, `POST /api/monitor/stocks`,
`DELETE /api/monitor/stocks/{id}`, `POST /api/monitor/read`, `POST /api/monitor/run`.

## Important limitations

- **Full sell-side reports are licensed.** Morgan Stanley, JPMorgan, Goldman Sachs etc. do not
  publish their equity research freely. The free tier reads *public coverage and summaries* about
  those calls, not the reports themselves. The `access_mode` field on `BrokerageSource` reserves a
  slot for paid adapters (AlphaSense, Capital IQ, LSEG, NewsAPI, broker portals) — plug one in behind
  `fetch_feed()` to upgrade without rewriting the pipeline.
- **Probabilities are estimates, not forecasts.** Move/up-move chances are a transparent heuristic
  over catalyst materiality, direction, confidence, recency and source diversity, and are labeled as
  estimates everywhere in the UI. A calibrated probability would need labelled historical outcomes
  and backtesting. The ranking itself remains an ordered, reasoned judgment.
- **Public scraping is rate-limited and best-effort.** Feeds that block or time out are logged and
  skipped; the rest of the pipeline continues. Google News may return HTTP 429 if you run the
  pipeline repeatedly in a short period; the live stream only pulls a small rotating slice of
  sources per tick to limit this. No tool can see the entire internet instantly: the stream covers
  the configured public feeds (Google News, Economic Times, NSE announcements, broker coverage) and
  pushes items as soon as those feeds publish them. Yahoo Finance price data can also be delayed or
  blocked; the detail view reports this instead of fabricating a chart.
- **Entity resolution is the weak point of the heuristic path.** Short tickers, exchange names
  ("BSE") and broker names can be misread. The LLM path materially improves this.
- **Not investment advice.** Verify every call against the original report before acting.

## Tests

```bash
cd backend
.venv/bin/python -m pytest -q
```
