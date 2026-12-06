# Arihant Desk — Engineering, Architecture & Product Audit

**Audit date:** 2026-12-03 · **Scope:** the whole repository (`backend/`, `agents/`, `frontend/`, tests, scripts, config) · **Method:** read every source file and followed call paths across layers. No code was changed.

## How to read this document

Each finding carries one of these labels:

| Label | Meaning |
|---|---|
| **[V] Verified** | Confirmed by reading the code path end to end. |
| **[P] Potential** | The code makes this likely, but it needs a run or load test to confirm. |
| **[R] Recommendation** | An architectural or product suggestion. |
| **[?] Investigate** | Not enough evidence either way. |

**What this audit could not do.** The workspace has no `backend/.venv`, no `frontend/node_modules`, no git history and no running database, so the test suite, the TypeScript build and the app itself were **not run**. All findings come from static reading. Model names come from `backend/.env`; secret values were not read.

---

## 1. Executive overview

**What the product is.** Arihant Desk is a single-user, locally hosted research dashboard for Indian (NSE/BSE) and US equities. It:

- pulls public RSS / Google News / NSE filings (optionally Firecrawl),
- tags stories with tickers and event types,
- estimates a "move chance",
- ranks a movement watchlist,
- extracts brokerage rating changes,
- builds a 07:30 IST morning list,
- uses two LangChain *deep agents* (Claude, with Gemini as fallback) to write news and brokerage summaries.

**Overall assessment.** The product is feature-rich and the defensive work is thoughtful: SSRF guard, NUL-byte cleaning, retention safety checks, model fallback and cost tracking. But it grew feature by feature without consolidation. The main problems are structural:

1. **Two parallel AI stacks.** A legacy LiteLLM wrapper (`backend/app/llm.py`) powers five features. With the current `.env` it is **switched off**: there is no `LLM_API_KEY`. Those five features silently fall back to keyword heuristics. A newer deepagents runtime (`agents/`) powers only summaries. The UI and `/api/status` report the legacy stack's state, so the app tells the user "No LLM is configured" while Claude is in use.
2. **Very large modules.**
   - `backend/app/routes.py` is 2,258 lines and holds most of the business logic.
   - `frontend/src/App.tsx` is 1,027 lines with 53 `useState` hooks and owns nearly every piece of state and every fetch.
3. **Async correctness and scalability.** `async def` endpoints run blocking database, network and LLM work on the event loop. Several timeouts don't actually limit anything. Many queries load whole tables, or one row at a time per item (N+1).
4. **Data-model integrity.** There are three incompatible event-type taxonomies, a duplicated Infosys ticker, references stored as JSON id arrays (no foreign keys), no migrations, and agent summaries that can be attached to the wrong story.
5. **No authentication.** Endpoints that spend money (agent runs) are callable by any webpage the user visits, through CSRF on localhost.

### Top 12 findings

| # | Priority | Finding | Label |
|---|---|---|---|
| F1 | Critical | Unauthenticated endpoints that spend money are open to cross-site POST from any website (CSRF to localhost) | P |
| F2 | Critical | Blocking sync work (DB, Yahoo, LiteLLM, classification) inside `async def` routes: `/generate`, `/feed/live`, `/feed/stream`, `/brokerage/refresh` | V |
| F3 | High | The agent time budget is a no-op: thread-local deadline set in one thread, checked in another | V |
| F4 | High | Agent timeout leaves the run going in the background, so the fallback model runs at the same time (double spend) | V |
| F5 | High | Legacy LLM stack is disabled in the current config, yet `/api/status` and the UI report it as *the* LLM state | V |
| F6 | High | News agent writes a summary onto the wrong story when it can't match a brief (`unmatched[0]` fallback) | V |
| F7 | High | Three conflicting event-type vocabularies. Morning-brief weights and NSE importance silently score most events as "other" | V |
| F8 | High | Infosys seeded twice (`INFOSYS`, `INFY`). `INFOSYS.NS` is not a real Yahoo symbol, so charts fail and signals are doubled | V |
| F9 | High | Each search keystroke closes and reopens the SSE stream. Each stream keeps a DB session open across 180 s sleeps | V / P |
| F10 | High | Full-table loads and N+1 queries on hot paths (`/feed`, `/movers`, `/history`, ingestion, classification) | V |
| F11 | High | The "Today" stack is stored in `localStorage` with no date check. Yesterday's stories stay under "Today" until something overwrites them | V |
| F12 | Medium | `with ThreadPoolExecutor(): future.result(timeout=…)` waits for the thread on exit, so the Yahoo timeouts never fire | V |

---

## 2. Technology stack inventory

| Layer | Technology | Where |
|---|---|---|
| Frontend | React 18.3, TypeScript 5.5 (strict), Vite 5.4, Recharts 2.15. No router, no state library, no CSS framework | `frontend/package.json` |
| Styling | One global `styles.css` (1,230 lines) with CSS variables and a light/dark theme | `frontend/src/styles.css` |
| Backend | FastAPI ≥0.115, Uvicorn, Pydantic v2, pydantic-settings | `backend/requirements.txt` |
| ORM / DB | SQLAlchemy 2.0, psycopg 3, PostgreSQL 16 bundled through `pgserver` (local, trust auth). Some SQLite paths remain | `backend/app/db.py`, `pg_local.py` |
| Scheduling | APScheduler `BackgroundScheduler`, running inside the API process | `backend/app/scheduler.py` |
| Background jobs | Raw `threading.Thread` plus job rows in the `agent_jobs` table | `backend/app/agent_jobs.py` |
| Ingestion | httpx (async), feedparser, BeautifulSoup | `backend/app/sources.py` |
| Market data | yfinance (Yahoo Finance; no key) | `analytics.py`, `quotes.py` |
| LLM — legacy | LiteLLM `completion()` (any provider). Default `gpt-4o-mini` | `backend/app/llm.py` |
| LLM — agents | LangChain `deepagents` 0.7, `langchain-anthropic`*, `langchain-google-genai` | `agents/` |
| Scraping (opt.) | Firecrawl v2 REST (`/search`, `/scrape`) | `backend/app/firecrawl_news.py` |
| Tests | pytest (79 tests, backend only) | `backend/tests/` |

\* `langchain-anthropic` and `python-dotenv` are imported but **not listed in `requirements.txt`** **[V]**. A clean install would fail on the Claude path and fall back to Gemini.

---

## 3. Current system architecture

```mermaid
flowchart LR
  subgraph Browser
    UI[React SPA<br/>App.tsx + 11 components]
    LS[(localStorage<br/>Today stacks, prefs)]
  end
  subgraph "API process (uvicorn, single)"
    R[routes.py<br/>~55 endpoints + business logic]
    P[pipeline.py<br/>ingest / classify / rank / extract]
    SRC[sources.py<br/>feed registry + fetch]
    AN[analytics.py / quotes.py<br/>Yahoo prices]
    LLM1[llm.py<br/>LiteLLM wrapper]
    SCH[APScheduler<br/>5 jobs]
    JOBS[agent_jobs.py<br/>threads]
    SVC[smart_news_service / brokerage_agent_service]
  end
  subgraph "agents/ (imported in-process)"
    NA[news_agent.py]
    BA[brokerage_agent.py]
    RT[runtime/llm.py<br/>model chain, timeouts, cost]
    T[tools.py<br/>LangChain tools → DB + network]
  end
  DB[(PostgreSQL 16<br/>pgserver, :5433)]
  EXT1[Google News RSS / NSE / ET]
  EXT2[Yahoo Finance]
  EXT3[Anthropic Claude]
  EXT4[Google Gemini]
  EXT5[Firecrawl]
  EXT6[LiteLLM provider - disabled]

  UI -- fetch /api, EventSource --> R
  UI <--> LS
  R --> P & SRC & AN & SVC & JOBS
  SCH --> P & NA
  P --> SRC & LLM1 & AN
  SVC --> NA & BA
  JOBS --> SVC
  NA & BA --> RT --> EXT3 & EXT4
  NA & BA --> T --> DB
  T --> SRC & AN
  R & P & AN --> DB
  SRC --> EXT1 & EXT5
  AN --> EXT2
  LLM1 -.-> EXT6
```

**How the layers talk to each other [V]:**

- **Browser → API:** the browser calls `/api/*` through the Vite proxy (`vite.config.ts`). The live feed uses one Server-Sent Events stream (`/api/feed/stream`). The watchlist polls every 30 s. Agent batch jobs are polled every 3 s.
- **No service layer.** Routes call pipeline functions and ORM queries directly.
- **Agents import the backend.** `agents/` imports `app.db` / `app.models` directly, putting `backend/` on `sys.path` at runtime. That makes the dependency two-way: the backend imports agents, and agents import the backend.
- **No authentication or authorization layer.** CORS allows only `localhost:5173`.
- **Caches are process-local dicts:**
  - preference interpretation: 900 s TTL
  - report pages: 1 h TTL
  - quotes: 30 s
  - search: 300 s
  - equity resolution: **no TTL, unbounded**

---

## 4. Folder and module breakdown

| Path | Lines | Responsibility | Assessment |
|---|---|---|---|
| `backend/app/main.py` | 70 | App factory. Runs `init_db()` **at import time**. Startup: seed data, catch up on the morning list, run retention, start the scheduler | Side effects at import make testing hard **[V]** |
| `backend/app/routes.py` | 2,258 | All 55 endpoints, plus feed ranking, diversification, NSE importance, Generate selection, summary composition, SSE loop, watchlist and status | **Mixed responsibilities.** It is the business layer **[V]** |
| `backend/app/pipeline.py` | 698 | Seeding, ingestion, classification, ranking, brokerage extraction, orchestration | Reasonable core, but full-table scans **[V]** |
| `backend/app/sources.py` | 560 | Feed registry, preference → LLM → search feeds, RSS fetch, article scraping | Registry, LLM call and HTTP client mixed together |
| `backend/app/analytics.py` | 459 | Headline → company extraction, Yahoo search, price indicators, LLM brief, template summaries, `news_with_signals` | Four unrelated jobs in one file |
| `backend/app/models.py` | 348 | 17 SQLAlchemy tables | See §11 |
| `backend/app/schemas.py` | 376 | Pydantic DTOs (forces UTC on the wire) | `MorningRunOut` and `MorningItemOut` are unused: morning routes return dicts |
| `backend/app/morning.py` | 240 | Morning-list scoring | Taxonomy mismatch (F7) |
| `backend/app/retention.py` | 248 | 7-day purge plus pruning of JSON id lists | Careful work; loads all parent rows into memory |
| `backend/app/live_session*.py` | 162 + 42 | Snapshots of market sessions | Fine |
| `backend/app/agent_jobs.py` | 260 | Persisted background-thread jobs | OK for one process; no recovery of `running` jobs after a restart **[V]** |
| `backend/app/smart_news_service.py`, `brokerage_agent_service.py` | 78 + 132 | Bridges to `agents/`. Each has its **own copy** of `_load_local_env` / `_api_key` | Duplicated three times (with `agents/env.py`) |
| `backend/app/firecrawl_news.py` | 267 | Firecrawl search + scrape | Off by default; the key is present but `FIRECRAWL_GENERATE_ENABLED` is unset |
| `backend/app/heuristics.py`, `probability.py`, `tickers.py`, `nifty50.py`, `market_session.py`, `quotes.py`, `report_content.py` | — | Deterministic helpers | Generally clean |
| `backend/app/demo.py` | 89 | Demo seed data | **Orphaned:** `seed_demo` is never called **[V]** |
| `backend/app/llm.py` | 58 | LiteLLM JSON completion | Legacy; disabled in the current config |
| `agents/runtime/` | 483 | Model chain, key checks, clients, cost tracker, `invoke_agent`, typed contracts | Best-designed module; has the two concurrency bugs F3 and F4 |
| `agents/news_agent.py`, `brokerage_agent.py` | 328 + 358 | Agent definitions and run loops | Near-duplicate structure (`_coerce_*`, `_build_cached`, `_rules_text`) |
| `agents/tools.py` | 427 | LangChain tools, DB reads, file and DB writes | Docstring says "no tool writes to the application database"; `save_report_brief` does **[V]** |
| `frontend/src/App.tsx` | 1,027 | Welcome screen, header, every fetch, SSE, Today stacks, Generate, agent polling, modals | **God component** |
| `frontend/src/components/*` | 2,100 | Mostly presentational panels | `MoversPanel` and `ReportDetailModal` fetch their own data, others get props. Inconsistent |
| `frontend/src/api.ts` | 161 | Typed fetch wrapper plus date formatting | Good start; no abort signals or caching |
| `frontend/src/TestPage.tsx` | 142 | `/test` page for `/api/smart-news` | Developer tool shipped in the main bundle |
| `backend/scripts/*` | 295 | One-off SQLite → Postgres migration | Fine |

---

## 5. Startup and execution flows

### 5.1 Startup

```mermaid
sequenceDiagram
  participant U as uvicorn
  participant M as app.main (import)
  participant DB as db.init_db
  participant PG as pg_local
  participant S as on_startup
  U->>M: import app.main
  M->>DB: init_db()  (at import time)
  DB->>PG: ensure_running(url) → initdb / pg_ctl start / createdb
  DB->>DB: Base.metadata.create_all + ALTER TABLE ... IF NOT EXISTS
  M->>M: import routes → pipeline, analytics, sources (no agents yet)
  U->>S: startup event
  S->>S: seed_reference_data (tickers, Nifty50, brokers)
  S->>S: ensure_today_morning (if ≥07:30 IST weekday)
  S->>S: run_retention() (purge >7 local days)
  S->>S: start_scheduler() — 5 jobs
```

**Configuration loading is split three ways [V]:**

- `config.Settings` reads `.env` **relative to the working directory**. It only works when started from `backend/`.
- `agents/env.py` and two service modules each load `../.env.local` (override) and then `backend/.env`.
- `firecrawl_news.py` reads `.env.local` itself on every Generate.

### 5.2 Request lifecycle (typical read)

```mermaid
sequenceDiagram
  participant C as Component
  participant A as App.tsx state
  participant API as api.ts request()
  participant R as FastAPI route
  participant DB as Postgres
  C->>A: user action (e.g. change range)
  A->>API: api.feed(...) / EventSource(streamUrl)
  API->>R: GET /api/feed?range=...
  R->>DB: SELECT news_items ... LIMIT limit*5
  loop every item (N+1)
    R->>DB: SELECT signals+tickers WHERE news_item_id=?
  end
  R->>DB: SELECT all news_views.news_item_id
  R-->>API: list[FeedItemOut] (UTC ISO)
  API-->>A: setFeed(items)
  A-->>C: props → render
```

There is no middleware beyond CORS. Validation is Pydantic `Query` constraints plus ad-hoc `HTTPException`s. Errors come back as `{detail}`, which `api.ts` turns into an `Error`.

### 5.3 Authentication flow

```mermaid
flowchart LR
  B[Any browser tab / any website] -->|no credentials required| API[/api/* on 127.0.0.1:8000/]
  API --> DB[(Postgres, trust auth on 127.0.0.1:5433)]
```

**There is no authentication [V].** Postgres is initialised with `--auth=trust` (`pg_local.py:init_cluster`). Safety depends entirely on binding to 127.0.0.1. See F1.

### 5.4 Live feed (SSE) flow

```mermaid
sequenceDiagram
  participant UI as App.tsx (EventSource)
  participant R as /api/feed/stream
  participant L as _live_ingest_lock
  participant F as sources.live_feeds
  participant P as ingest_news / classify_news_items
  UI->>R: open stream (range, market, q, keywords, preference)
  R-->>UI: event: state, event: feed (initial)
  loop every 180 s while connected
    R->>R: _session_state(market)
    alt market open
      R->>L: acquire (shared across tabs per tick)
      L->>F: 2–3 rotating feeds (+ preference feed → LLM)
      F->>P: insert new items → classify (SYNC, on event loop)
      R->>R: _unified_feed() (SYNC DB, N+1)
      R-->>UI: feed (if ids changed) or ping
    else closed
      R->>R: save_snapshot once
      R-->>UI: feed (stored) / ping paused
    end
  end
```

### 5.5 Generate flow (the heaviest request)

`POST /api/generate` (`routes.py:1361`) runs these steps in order, inside **one** async request:

1. Preference → LiteLLM (async-wrapped).
2. Load **every** `Generation.item_ids` and `report_ids` into Python sets.
3. `ingest_brokerage`: about 16 Google News feeds. Each thin item triggers an article scrape.
4. `generation_feeds`: about 31 news feeds, plus rotations and an optional Firecrawl search and up to 20 scrapes.
5. `classify_news_items(db)`: **synchronous**, over all unclassified items from the last 60 days, with LiteLLM per item if enabled.
6. `analyze_brokerage_reports(db)`: **synchronous**, over **all** reports.
7. `build_rankings(db)`: **synchronous**, with one LLM call if enabled.
8. Select unseen news, apply diversity, build the timeline and digest, save a `Generation`.

Steps 5–7 block the event loop **[V]**. While they run, every other request (including SSE pings and quote polling) waits.

### 5.6 Background processing

```mermaid
flowchart TB
  SCH[APScheduler in API process]
  SCH -->|Mon–Fri 07:30 IST| PIPE[run_pipeline_sync: ingest → classify → rank → brokerage → morning]
  SCH -->|every 3 min, market hours| AUTO[run_auto_summaries → news agent on 2 newest unsummarised]
  SCH -->|every 5 min, 0–45 min after close| SNAP[save_closed_sessions]
  SCH -->|00:05 IST and 00:05 ET| RET[run_retention]
  API[POST /brokerage/agent-summaries] --> THR[threading.Thread → run_report × N] --> JOBROW[(agent_jobs row)]
```

**Risks [V]:**

- With several uvicorn workers, each worker starts its own scheduler, so jobs would run N times.
- A job left in `running` state when the process restarts is never resumed or marked failed.

---

## 6. Feature-by-feature analysis

### 6.1 Status matrix

| # | Feature | Frontend | Backend | Status |
|---|---|---|---|---|
| 1 | Welcome / splash | `App.tsx:741` | — | Fully implemented (friction, see §9) |
| 2 | Today's briefing strip | `SummaryStrip.tsx` | `GET /summary` | Implemented. "Tracked items" is mislabelled |
| 3 | Stock news feed (Today/Session/24h/3d/7d) | `NewsFeedPanel.tsx`, `App.tsx` | `/feed`, `/feed/stream`, `/feed/live` | Implemented. Performance issues |
| 4 | Live SSE stream | `App.tsx:278` | `/feed/stream` | Implemented. Reconnect churn (F9) |
| 5 | Instant news (NSE + Nifty 50) | `NewsFeedPanel` | `universe=nifty50` | Implemented. Copy says "every 15 s"; the server polls every 180 s **[V]** |
| 6 | Category keyword filter (142) | `KeywordPicker`, `categories.ts` | `_keywords_match` | Implemented. Logic duplicated in TS and Python |
| 7 | Browsing preference | `App.tsx` form | `sources.preference_*` | **Partially working:** LLM interpretation is disabled in the current config, so it falls back to a raw search phrase |
| 8 | Generate + batch numbering | header button | `POST /generate` | Implemented. Slow, blocks the loop, `batch_no` race |
| 9 | History (batches + viewed) | `HistoryPanel` | `/history`, `/history/viewed`, `/news/{id}/view` | Implemented. N+1 |
| 10 | Card "Summary" modal | `NewsSummaryModal` | `GET /news/{id}/summary` | Implemented. Shows the agent summary, else a template. Agent path shows the company name as a "key point" (F6b) |
| 11 | Story detail + chart + brief | `NewsDetailModal` | `/news/{id}/analytics`, `POST /news/{id}/brief` | Implemented. "Generate brief" is template-only in the current config (LiteLLM off) |
| 12 | Morning brief | `MorningPanel` | `/morning*`, scheduler | Implemented. Scoring is skewed by the taxonomy mismatch (F7) |
| 13 | Movement watchlist (rankings) | `MoversPanel` | `/movers`, `build_rankings` | Implemented. Always heuristic in the current config; N+1 evidence queries |
| 14 | Priority companies + live quotes | `MoversPanel` | `/watchlist*` | Fully implemented |
| 15 | Brokerage actions | `BrokeragePanel` | `/brokerage/actions`, `analyze_brokerage_reports` | Implemented. Extraction is heuristic only in the current config |
| 16 | Brokerage reports + refresh | `BrokeragePanel` | `/brokerage/reports`, `/brokerage/refresh` | Implemented |
| 17 | Report detail + page extract | `ReportDetailModal` | `/reports/{id}`, `/reports/{id}/content` | Implemented. Google News links can't be extracted (handled clearly in the UI) |
| 18 | Brokerage agent brief (single) | `ReportDetailModal` | `POST /reports/{id}/agent-summary` | Implemented |
| 19 | Brokerage agent batch job | `App.runAgentSummaries` | `/brokerage/agent-summaries`, `/brokerage/agent-jobs/{id}` | Implemented |
| 20 | Agent jobs list and cost meter | — | `/agent/jobs`, `/agent/costs` | **Backend only, no UI.** Auto-summary costs are not recorded |
| 21 | Auto news summaries | (visible through the Summary modal) | `auto_summary.py` | Implemented. No cost tracking; possible wrong-story mapping |
| 22 | Saved live sessions | `SavedSessions.tsx` | `/live-session*`, `/live-sessions*` | Implemented |
| 23 | 7-day retention | — | `retention.py`, `/maintenance/retention` | Implemented. Leaves rankings and brokerage data unbounded |
| 24 | Smart-news batch test page | `TestPage.tsx` (`/test`) | `GET /smart-news` | Developer tool. Writes `agents/outputs/briefs.jsonl` |
| 25 | Firecrawl in Generate | — | `firecrawl_news.py` | Implemented but **disabled** (flag unset) |
| 26 | Manual pipeline steps | — | `/jobs/run`, `/jobs/{step}`, `/reference/seed` | Backend only. No UI, no auth |
| 27 | Demo data | `is_demo` badges | `demo.py` | **Orphaned:** never seeded |
| 28 | Typed AI jobs (`StoryClassification`, `StoryBrief`, `NewsFilterSpec`) | — | `agents/runtime/contracts.py` | **Planned, not implemented:** referenced only by tests |
| 29 | Paid brokerage adapters (`access_mode=paid`) | — | `BrokerageSource.access_mode` | Planned, not implemented |

### 6.2 Feature deep dives (main paths)

#### Stock news feed — `GET /api/feed` and `/feed/stream`

**What it does.** A filtered, deduplicated, publisher-diverse list of stories for a time window.

**Trace:**

1. `NewsFeedPanel` range button → `App.changeRange` (`App.tsx`).
2. The SSE `useEffect` restarts → `EventSource(api.streamUrl(...))`.
3. `routes.feed_stream` → `_unified_feed` (`routes.py:516`):
   1. `_range_cutoff`
   2. `SELECT … LIMIT limit*5|10`
   3. `_feed_from_news` per row, which calls `news_with_signals` → one query per row
   4. `_seen_news_ids` (loads every view)
   5. NSE / Nifty filter
   6. `_matches`
   7. `_ordered_for_range`
   8. `_diversify_feed_sources`
4. The `feed` SSE event → `setFeed`.

**Coupling.**

- Filtering is done twice. The server filters by `q` and `keywords`. In generation mode, the client filters again with `NewsFeedPanel.matches` and `categories.matchesKeywords`, which duplicates `routes._keywords_match`.
- The NSE-announcement check is duplicated: `routes._is_nse_announcement` and `App.isNseAnnouncement`.

**Ordering.** Today's limit of `0` means "up to 1,000", which can mean 1,000+ per-item signal queries for each stream push.

#### Generate and history

**What it does.** Builds a numbered, never-repeating batch per market.

**Issues [V]:**

- `limit = max(limit, 30)` (`routes.py:1381`) overrides any user choice below 30. The UI enforces the same `MIN_BATCH`, so this is consistent, but the 10/20 options in the "Show" selector never apply to Generate. The hint "Range and count above apply to the next Generate click" is wrong for count.
- `batch_no = rotation + 1` comes from `COUNT(*)` with no unique constraint. Two concurrent Generate clicks get the same number.
- On success, the frontend replaces local history with `[summary, ...prev.filter(item => item.market !== gen.market)]` (`App.tsx:698`). That briefly hides all earlier batches for the market until the refetch arrives.

#### Morning brief — `morning.build_morning_list`

- Scores brokerage actions and news signals from the last 48 h, clips to 10, and computes `probability = min(0.95, 0.30 + |score|)`.
- `NEWS_WEIGHTS` keys (`order_win`, `merger`, `acquisition`, `policy`, `fundraise`, `management`) never occur. Pipeline and heuristic event types are `order_contract`, `merger_acquisition`, `policy_regulatory`, `management_change`, `ofs_stake_sale`, `ipo_listing`. So most news gets the `other` weight of 0.04 **[V]** (F7).

#### Movement watchlist — `build_rankings` and `/movers`

- Groups 14 days of signals by ticker, computes the heuristic move chance, and tries `_llm_rankings`. LiteLLM is off, so it uses `_heuristic_rank`.
- A new set of 15 `Ranking` rows is inserted on every Generate and every daily run, and they are **never deleted** **[V]**.
- `/movers?limit=50` (the frontend asks for 50) runs `_evidence_for`: up to 12 evidence ids × 2 queries × 50 rows, so about 1,200 queries **[V]**.

#### Brokerage agent brief

**Trace:**

1. `ReportDetailModal.generateAgentBrief` → `POST /reports/{id}/agent-summary`.
2. `asyncio.to_thread(run_report)`.
3. `brokerage_agent.run_report_agent`:
   1. Model chain: `anthropic:claude-sonnet-5` → `google_genai:gemini-3.5-flash`.
   2. `create_deep_agent(tools=BROKERAGE_TOOLS, response_format=BrokerageBrief)`.
   3. The agent calls `get_brokerage_report`, `get_report_rating_calls` and `read_report_page` (httpx) or `fetch_related_coverage`, then `save_report_brief`.
4. The structured response is saved again through `save_report_summary_payload`.
5. If both models fail, a `_heuristic_brief` is saved with `status="fallback"`.

**Integration.**

- The agent writes to the DB through a tool **and** the caller writes again, so every successful run writes twice.
- `model` is empty in the tool-written row until the second write.

#### Priority watchlist and quotes

- Well separated: `quotes.py` has a pool, TTL cache and timeouts; `MoversPanel` debounces search (350 ms) and polls only when the tab is visible.
- This is the cleanest feature in the repo and is a good pattern to copy.

---

## 7. LLM and AI integration audit

### 7.1 Providers, SDKs and configuration

| Stack | SDK | Configured by | Current state (from `backend/.env`) |
|---|---|---|---|
| **Agents** (`agents/runtime/llm.py`) | `langchain_anthropic.ChatAnthropic`, `langchain_google_genai.ChatGoogleGenerativeAI`, `deepagents.create_deep_agent` | `ANTHROPIC_API_KEY` (valid `sk-ant-` prefix), `CLAUDE_MODEL=anthropic:claude-sonnet-5`, `CLAUDE_MODEL_FAST=anthropic:claude-haiku-5-5`, `GOOGLE_API_KEY` / `GEMINI_API_KEY`, `SMART_NEWS_FALLBACK_MODEL` / `BROKERAGE_AGENT_FALLBACK_MODEL=gemini-3.5-flash`, optional `SMART_NEWS_MODEL`, `BROKERAGE_AGENT_MODEL`, `GEMINI_MODEL` | **Active** |
| **Legacy** (`backend/app/llm.py`) | `litellm.completion`, `response_format=json_object`, `temperature=0.1`, `timeout=60` | `LLM_API_KEY`, `LLM_MODEL` (default `gpt-4o-mini`), `LLM_ENABLED` | **Inactive:** no `LLM_API_KEY`, so every call returns `None` and the heuristic fallback runs |

**[?] Investigate:** `CLAUDE_MODEL=anthropic:claude-sonnet-5` doesn't follow the naming of the other configured model (`claude-haiku-5-5`). If the id is invalid, every brokerage brief pays for a failed Claude call and then falls back to Gemini (marked `status="fallback"`). Check `brokerage_summaries.status` / `model` in the database. The README also documents an outdated default (`gemini-4-hydrogen`).

### 7.2 Feature → LLM mapping

| Feature | Provider | Exact model (current config) | Implementation files | Purpose | Live now? |
|---|---|---|---|---|---|
| Auto news summaries (every 3 min, 2 stories) | Anthropic → Google | `claude-haiku-5-5` → `gemini-3.5-flash` | `backend/app/auto_summary.py`, `agents/news_agent.py:run_news_summaries`, `agents/tools.py` | Two-sentence summary, ticker, sentiment per story | Yes |
| Smart-news batch (`/api/smart-news`, `/test`) | Anthropic → Google | `claude-haiku-5-5` → `gemini-3.5-flash` | `smart_news_service.py`, `news_agent.run_smart_news`, `TestPage.tsx` | Deduplicate and brief the newest N stories; append to JSONL | Yes (dev tool) |
| Brokerage report brief (single and batch) | Anthropic → Google → heuristic | `claude-sonnet-5` (verify) → `gemini-3.5-flash` → `heuristic-fallback` | `agents/brokerage_agent.py`, `brokerage_agent_service.py`, `agent_jobs.py` | Headline, rating, tickers, sentiment, 3–5 points, relevance | Yes |
| News classification | LiteLLM | `gpt-4o-mini` (default) | `pipeline._llm_news_classification` | Event / direction / materiality / confidence / reasoning | **No → heuristics** |
| Movement ranking rationale | LiteLLM | `gpt-4o-mini` | `pipeline._llm_rankings` | Order the candidates and write reasoning | **No → heuristics** |
| Brokerage rating extraction | LiteLLM | `gpt-4o-mini` | `pipeline._llm_brokerage_extraction` | Broker, ticker, action, ratings, targets | **No → regex** |
| Detail-modal "Generate brief" | LiteLLM | `gpt-4o-mini` | `analytics.brief_reasoning` | Two-sentence catalyst plus price context | **No → template** |
| Browsing-preference interpretation | LiteLLM | `gpt-4o-mini` | `sources._interpret_preference` | Free text → topics plus allow-listed publishers | **No → raw text query** |
| Morning brief | none | — | `morning.py` | Heuristic only (`method="heuristic"`) | — |
| Typed jobs (classify / story brief / filter) | — | — | `agents/runtime/contracts.py` | Schemas only | Planned |

### 7.3 Execution flow — agent path

```mermaid
sequenceDiagram
  participant Caller as route / scheduler
  participant RA as run_report_agent / run_news_summaries
  participant DL as deadline.set_budget (thread-local!)
  participant IA as invoke_agent (ThreadPoolExecutor)
  participant DA as deepagents graph
  participant M as ChatAnthropic / ChatGoogle (45 s, 0 retries)
  participant T as tools (check deadline.expired())
  Caller->>RA: report_id / ids
  RA->>DL: set budget 90 s (caller thread)
  loop model in chain [primary, fallback]
    RA->>IA: invoke(messages, recursion_limit=12, timeout=105/120)
    IA->>DA: agent.invoke in worker thread
    DA->>M: system prompt (base + rules.md / AGENTS.md) + task JSON
    M-->>DA: tool calls
    DA->>T: tool (runs in worker thread → no deadline set → never expires)
    T-->>DA: JSON string
    DA-->>IA: structured_response (Pydantic) or messages
    IA-->>RA: result / TimeoutError (worker keeps running!)
    RA->>RA: _coerce_* → validate → save to DB
  end
  RA->>RA: all failed → heuristic brief (brokerage) / RuntimeError (news)
```

**Prompt construction [V]:**

- **System prompt:** `BASE_SYSTEM_PROMPT` plus `<agent_memory>` holding `AGENTS.md` (news) or `agents/rules/brokerage.md` (brokerage), stripped of HTML comments and capped at 12k characters. On top of that, deepagents adds its own long system prompt and its built-in tools (todo list, virtual filesystem, `task` sub-agent).
- **User prompt:** a numbered instruction list plus the article or report JSON (bodies truncated to 1,500 characters).
- **Templates are Python string constants.** The rules live in Markdown files, and the rule text is repeated in three places (rules file, base prompt, task text).
- **No conversation history.** Every run is single-shot.
- **Non-streaming.**
- **Output:** `response_format=<Pydantic>`. If that is missing, a regex pulls `{.*}` out of the last message.

**Execution flow — legacy path [V].** `complete_json(system, user)` → LiteLLM with JSON mode → `_extract_json` → field-by-field allow-list validation in the caller → heuristic fallback when the result is `None`. It is synchronous and has no retry.

### 7.4 Reliability, cost and consistency findings

| ID | Finding | Evidence | Label |
|---|---|---|---|
| AI-1 | **The deadline budget is a no-op.** `set_budget` writes `threading.local` in the caller thread; tools run in the `invoke_agent` worker thread (and LangGraph's executors), where `deadline` is unset, so `expired()` always returns False | `agents/deadline.py:13`, `agents/runtime/llm.py:308-334` | V |
| AI-2 | **A timed-out run keeps going.** `pool.shutdown(wait=False, cancel_futures=True)` can't cancel a future that is already running. After a `TimeoutError` the loop starts the fallback model while the primary is still calling the model and tools, so you pay twice and can get two DB writes | `agents/runtime/llm.py:334` | V |
| AI-3 | **Wrong-story writes.** In `_save_report`, any brief that can't be matched by URL, title or company is assigned to `unmatched[0]`. Because the agent is *told* to deduplicate and rewrite headlines, this can attach a summary to a different story | `agents/news_agent.py:215-217` | V |
| AI-4 | **Schema misuse.** `NewsAgentSummary.key_points` stores `[company]`. `/news/{id}/summary` shows it both as `company_name` and as the bullet list, so the "key points" section shows just a company name | `news_agent.py:231`, `routes.py:1680` | V |
| AI-5 | **Status misreporting.** `/api/status.llm_enabled` and `llm_model` describe LiteLLM only. The preference bar says "No LLM is configured yet" while Claude is producing summaries | `routes.py:1960`, `App.tsx` preference note | V |
| AI-6 | **Deep agent for single-shot tasks.** The news-summary job needs no tools: the articles are already in the prompt. Running it through `create_deep_agent` adds the planning, filesystem and sub-agent prompts and up to 12 graph steps. A plain structured-output call would be cheaper and faster | `news_agent._build_cached` | R |
| AI-7 | **No cost tracking for auto summaries or smart-news.** Only brokerage batch jobs write `agent_jobs` rows. The most frequent job (every 3 min) never shows up in `/agent/costs` | `auto_summary.py`, `agent_jobs.py` | V |
| AI-8 | **Retry churn.** Stories the agent drops as duplicates get no summary row, so `pending_news_ids` picks them again every 3 minutes for 180 minutes | `auto_summary.pending_news_ids` | P |
| AI-9 | **Three event-type taxonomies.** Heuristics and pipeline: `order_contract`, `merger_acquisition`, … Morning and NSE importance: `order_win`, `merger`, … Contracts: `results`, `order_win`, `contract`, … | `heuristics.py:9-19`, `morning.py:31`, `routes.py:420`, `contracts.py` | V |
| AI-10 | **Injection-reachable write tool.** `save_report_brief(report_id, …)` accepts any `report_id`, so injected text in a scraped page could make the model overwrite another report's brief. The caller's later write fixes only the current report | `agents/tools.py:400` | P |
| AI-11 | **SSRF via redirects.** `read_report_page` (URL chosen by the model) checks that the *initial* host is public but follows redirects without re-checking. `sources.scrape_article` (RSS item links) has no guard at all | `report_content.py:189-197`, `sources.py:460` | P |
| AI-12 | **Key and env loading copied three times**, each with `override=True` on every call, which mutates `os.environ` from request threads | `agents/env.py`, `smart_news_service.py:_load_local_env`, `brokerage_agent_service.py:_load_local_env` | V |
| AI-13 | **No rate limiting or concurrency cap** on agent endpoints. `POST /reports/{id}/agent-summary` can be fired in parallel without limit | `routes.py:1004` | V |
| AI-14 | **Duplicate model calls on cache misses.** `cached_summary()` calls `_model_chain()`, which reloads env files, to fill `model_requested` on every cached read | `brokerage_agent.py:cached_summary` | V (minor) |
| AI-15 | **Good:** explicit client timeouts (45 s), `max_retries=0`, key-format check, model fallback, Pydantic output contracts, heuristic fallback for brokerage, article text labelled as untrusted data | `runtime/llm.py` | V |

### 7.5 Recommended AI orchestration **[R]**

Merge the two stacks into **one `ai/` service with typed jobs**. The `contracts.py` file already points this way.

```mermaid
flowchart LR
  subgraph Callers
    PIPE[pipeline: classify / rank / extract]
    API[routes: brief, preference, report brief]
    JOB[scheduler: auto summaries]
  end
  subgraph "ai/ (single module)"
    REG[Job registry<br/>job → contract, prompt file, model tier, cache key]
    ROUTER[Model router<br/>tier fast|smart → chain from settings]
    EXEC[Executor<br/>timeout via cancellable async, budget passed explicitly, retries w/ jitter]
    CACHE[(ai_results table<br/>hash(job, input, prompt_ver) → output)]
    METER[(usage table: every call)]
  end
  PIPE & API & JOB --> REG --> CACHE
  REG --> ROUTER --> EXEC --> P1[Claude] & P2[Gemini]
  EXEC --> METER
```

Principles:

1. **One config source** (`Settings`) for keys and model tiers. Delete `llm.py`, or make it a thin adapter that routes through the same executor.
2. **Plain structured-output calls for single-shot jobs** (classification, story brief, preference parsing). Keep deepagents only where tools add value (brokerage brief: page fetch and related coverage).
3. **Pass the budget explicitly** (an argument or `contextvars` copied into the worker) and make the executor cancel on timeout. With async LangChain (`ainvoke`) plus `asyncio.wait_for`, the work is actually cancelled.
4. **Cache by content hash.** Today the auto-summary and brokerage briefs persist, but classification would be recomputed.
5. **Batch classification.** Send 10–20 stories in one call using `ClassifyStoriesResult`, not one call per story.
6. **Record usage for every call**, not just brokerage batches. Surface the cost meter in the UI.
7. **One event-type enum,** shared by the heuristics, LLM prompts, morning weights, NSE importance and the frontend labels.

---

## 8. Frontend architecture audit

### 8.1 Current structure

```
frontend/src/
├── main.tsx            path switch: "/" → App, "/test" → TestPage
├── App.tsx             1,027 lines · 53 useState · all fetch/SSE/localStorage/Generate/agent polling
├── api.ts              typed fetch wrapper + date formatting
├── types.ts            385 lines, all DTOs
├── categories.ts       142 keywords + client-side matcher
├── styles.css          1,230 lines, global
├── TestPage.tsx        developer page
└── components/         11 components (panels + modals), mixed data ownership
```

### 8.2 Problems found [V]

| Problem | Evidence | Impact |
|---|---|---|
| **God component** | `App.tsx`: 53 `useState`, about 15 `useEffect`, 20+ handlers, plus the welcome screen, header, tabs and modals | Every change touches one file; heavy re-renders; hard to test |
| **Prop drilling** | `NewsFeedPanel` takes **30 props** | Brittle; components hard to reuse |
| **Inconsistent data ownership** | `MoversPanel`, `ReportDetailModal` and `SavedSessions` fetch their own data. Movers, actions, reports and history are fetched in `App` and passed down | No single pattern |
| **SSE effect tied to typing** | The SSE `useEffect` depends on `query` and `keywordParam` (`App.tsx:335`). Each keystroke closes the `EventSource` and opens a new one, and the server runs a full `_unified_feed` for each | Server load; flicker; F9 |
| **Data loaded before it's needed** | `load()` fetches status, summary, `movers?limit=50` (≈1,200 DB queries) and `brokerage/actions?limit=300` on every refresh token, whichever tab is open | Slow first paint and wasted work |
| **Business logic in the UI** | Today-stack merge, NSE filtering (`App.tsx:46-52`), batch clamping and re-filtering generated items (`NewsFeedPanel.matches`) | Duplicates the backend rules |
| **Today stack never expires** | `readTodayStacks()` (`App.tsx:54`) has no date key. Retention deletes the items server-side, but the stale cards stay and give 404s | Wrong "Today" content; F11 |
| **No request cancellation or caching** | `api.request` has no `AbortSignal`; components use `let active` flags | Races; repeated fetches |
| **Copy that doesn't match behaviour** | "rotates … every 15 seconds" vs 180 s; "Updated continuously" on the briefing strip, which loads once | Erodes trust |
| **Dev page in the production bundle** | `TestPage` is imported by `main.tsx` | Minor |

### 8.3 Proposed structure **[R]**

Organise by feature, with a small shared kernel and a server-state library. **TanStack Query is justified here:** the app re-implements caching, de-duplication, polling, `active` flags and refetch-on-token by hand in more than 10 places.

```
frontend/src/
├── app/
│   ├── App.tsx               layout + tab routing only (~150 lines)
│   ├── providers.tsx         QueryClient, Theme, Market context
│   └── routes.tsx            /, /test (lazy)
├── shared/
│   ├── api/client.ts         request(), AbortSignal, error type
│   ├── ui/                   Button, Chip, Modal (focus trap), Drawer, Table, EmptyState, Tabs, Segmented
│   ├── format/               dates, money, percent
│   └── market/               MarketContext (market, session state)
├── features/
│   ├── news/
│   │   ├── api.ts            useFeed, useLiveStream (debounced params), useNewsSummary, useNewsDetail
│   │   ├── components/       NewsFeedPanel, NewsCard, FeedControls, KeywordPicker, SummaryModal, DetailModal
│   │   └── model.ts          range rules, keyword matching (one copy)
│   ├── generate/             useGenerate, GenerateButton, today stack store (date-keyed)
│   ├── history/
│   ├── morning/
│   ├── movers/               rankings + priority watchlist (split into 2 components)
│   ├── brokerage/            actions, reports, ReportModal, useAgentJob (polling)
│   └── briefing/             SummaryStrip
└── styles/
    ├── tokens.css            colour, type scale, spacing, radius
    └── *.module.css          per feature
```

**How the modules talk to each other:**

- Features never import each other's components. Cross-feature navigation, such as "open story from History", goes through a small `ui-store` (`openStory(id)`, `openReport(id)`) built on Context or Zustand.
- Server state lives in Query hooks.
- Global state is only market, theme and the open modal.

**Migration (incremental, no big bang):**

1. Add `QueryClientProvider`.
2. Move `api.ts` into `shared/api`.
3. Extract the modals and their fetch effects into `features/*/hooks`.
4. Pull the SSE logic into `useLiveStream`, with debounced `query` and `keywords` and parameters sent once per stream.
5. Split `App.tsx` by tab.
6. Introduce `shared/ui/Modal` with a focus trap and swap each modal over to it.
7. Split `styles.css` into tokens plus per-feature modules last, because it's purely mechanical.

---

## 9. UI/UX and product audit

### 9.1 User journeys and friction

| Journey | Steps today | Friction | Recommendation |
|---|---|---|---|
| Open the app | Splash → click **TAP** → dashboard | A mandatory gate on **every** load; `aria-hidden` on the app until the click (`App.tsx:774`) | Show the splash once per session (sessionStorage) or skip it entirely. Never hide the app from assistive tech |
| Read today's news | Briefing strip (4 stats + 3 headlines + calls) and preference bar sit **above** the tabs on every tab | The feed starts about one screen down; the briefing repeats on every tab | Put the briefing on a "Home" tab or make it collapsible. Keep the tab bar right under the header (sticky) |
| Find news about a stock | Type in search → stream reconnects per key | Flicker; "Loading" states | Debounce 300 ms; filter the current list on the client and refetch on submit |
| Understand a story | Card → modal (summary or full) | Two different modals ("Summary" vs card click) with overlapping content. The Summary chip only appears when a ticker exists | One story drawer with tabs: *Brief · Chart · Sources*. The agent summary appears first when it exists |
| Get fresh news | Generate (header) vs Live chip vs Instant ▶ Run vs Brokerage ↻ Refresh vs Agent summaries | Five "refresh" ideas with different scopes; Generate's effect on "Today" is hard to predict (stacked batches) | Rename Generate to **"Fetch new batch"** and explain what it does. Merge Live chip and Run into one stream toggle. Make a background job indicator part of the header |
| Brokerage brief | Brokerage → Reports → open → "Agent brief" → 10–100 s spinner | No progress, no cost, no "cached" badge | Show steps (Reading source · Summarising · Saved). Show the model and whether it was cached; disable with an ETA |
| Batch agent summaries | Click → banner text updates every 3 s for up to 20 min | Progress appears only as banner text; leaving the tab loses it | A job tray in the header showing persistent job progress (from `/agent/jobs`) |

### 9.2 Screen-by-screen

**Header and status bar.**

- *Works:* market selector, theme toggle, batch size.
- *Problems:* the batch input (30–100) sits next to Generate, but the feed's "Show" selector (10–100) is a different concept. The status bar mixes market state with DB counts that users don't care about ("123 news · 45 brokerage notes").
- *Change:* left = brand + market selector; right = session pills (🟢 India open · ◷ US pre-open), job tray and a primary "Fetch batch" button with the batch size in an overflow menu.

**Today's briefing.**

- "Tracked items" shows the **total news count** but links to the movement watchlist, which is mislabelled.
- Headline timestamps ignore the market timezone (`formatDate(headline.published_at)` without a market).
- *Change:* stats should be **Today's news**, **New buys**, **Downgrades**, **Watchlist movers**, each going to a filtered view. Add the market timezone.

**Browsing preference bar.**

- It is always visible on News and Movers, but it only affects Generate and live feeds.
- Its status text is wrong (AI-5).
- *Change:* move it into a "Feed settings" popover next to the filters, and show the parsed topics and publishers as chips after Apply.

**Stock news panel.**

- *Works:* clear range semantics, SEEN/UNSEEN badges, timezone labels, keyboard-accessible cards.
- *Problems:*
  - The order flips between ranges: newest-first for Today/Session, oldest-first for 24h/3d/7d. That is surprising, and "TOP HEADLINE" only shows on newest-first views.
  - Three toggle groups in a row (view, live and range, limit) plus a search row plus chips makes a dense control area.
  - "No confirmed stock · chart may be unavailable" appears on many cards.
- *Change:*
  - Default every range to newest-first, with a sort toggle.
  - Group controls as: **[All | Instant] · [Today | Session | 24h | 3d | 7d] · Search · Categories · Sort**.
  - Show the stream state as a small dot in the panel header.
  - Drop the "no confirmed stock" note; leave the ticker area empty.

**Instant news.**

- It needs a "Run" click to start, while the main feed streams automatically. That's inconsistent.
- *Change:* make it auto-start like the main feed, or make both views manual.

**Story detail modal.**

- *Works:* chart, MA20, RSI and returns, estimate disclaimer.
- *Problem:* in the current config, "Generate brief" returns the same template every time (LiteLLM off), which looks broken.
- *Change:* use the agent summary path, or hide the button when no model is available.

**Morning brief.**

- *Change:* show *why each stock is here* (brokerage vs news) as icons. Show the build time and the 48 h window, and explain that probability is a heuristic.

**Movement watchlist.**

- Two unrelated features share one tab: the priority watchlist with live quotes, and the AI ranking.
- *Change:* split them into **Watchlist** (pinned, live) and **Movers** (ranking). Make ranking rows keyboard-focusable; today they are `tr onClick` only.

**Brokerage desk.**

- The tab count adds actions and reports, and reports only load after the tab is opened, so the count changes when you click in.
- *Change:* show separate counts and filter chips for buys, downgrades and target changes.

**History.**

- *Change:* add date grouping and search.

**Saved sessions / Report modal.**

- *Report modal:* no focus management (unlike the news modal).

### 9.3 UI consistency [V]

- **Type scale:** 24 distinct `font-size` values. About 110 declarations are 9–12 px (37 × 12 px, 37 × 11 px, 28 × 10 px, 7 × 9 px, 1 × 8 px). Text that small hurts readability. Recommend a six-step scale (12/14/16/20/24/32) as tokens.
- **Colour:** 72 CSS custom properties exist, but 98 distinct hard-coded hex values are still used across `styles.css`.
- **Buttons:** `btn`, `btn-primary`, `btn-ghost`, `btn-small`, `live-chip`, `summary-chip`, `keyword-open`, `welcome-tap`, `instant-run`, `wl-result` and `drawer-close` are ad-hoc variants. Consolidate into Button (variant × size) plus Chip.
- **Overlays:** modals (`modal-backdrop`) and the drawer (`drawer-backdrop`) behave differently: focus, Escape, `role`.
- **Icons:** Unicode glyphs (☀ ☾ ↗ ⌁ ◷ ▤ ⚡ ▶ ↻). They render inconsistently across operating systems and have no accessible names.

### 9.4 Responsive design and accessibility

| Area | Finding | Label |
|---|---|---|
| Breakpoints | Only 600 / 760 / 1000 px. The header holds 5 controls and the feed controls three groups, so overflow on tablet widths is likely | P |
| Focus trap | No modal traps focus. Only `NewsDetailModal` moves focus in and restores it. `ReportDetailModal`, `NewsSummaryModal`, `KeywordPicker` and the movers drawer don't | V |
| Escape | `KeywordPicker` (a modal) and the movers drawer have no Escape handler | V |
| Dialog semantics | Movers drawer and KeywordPicker lack `role="dialog"` / `aria-modal`. `ReportDetailModal` has no `aria-label` | V |
| Clickable rows | Movers rows are `<tr onClick>`, not focusable | V |
| Colour-only meaning | Up/down ticker tags rely on colour (`ticker-tag up/down`), with only "↑%" text | V |
| Reduced motion | Handled (`prefers-reduced-motion`) | V (good) |
| Focus styles | A global `:focus-visible` outline exists | V (good) |
| Hidden app | `aria-hidden={!entered}` hides the entire app until TAP is clicked | V |

---

## 10. Backend, API and integration audit

### 10.1 Endpoint inventory (55)

| Group | Endpoints | Notes |
|---|---|---|
| Meta | `GET /health`, `/status`, `/summary`, `/brokerage/sources` | `/status` runs 7 COUNT queries plus a UNION query on every call |
| News | `GET /feed`, `POST /feed/live`, `GET /feed/stream`, `GET /news`, `GET /news/{id}/analytics`, `GET /news/{id}/summary`, `POST /news/{id}/brief`, `POST /news/{id}/view` | `api.news` and `api.feed` are defined in `api.ts` but never called; the UI uses only `/feed/stream` and `/feed/live`. `GET /news` and `GET /feed` are unused by the UI **[V]** |
| Generate and history | `POST /generate`, `GET /history`, `/history/viewed`, `/history/{id}` | |
| Live sessions | `POST /live-session/snapshot`, `GET /live-session/current`, `/live-sessions`, `/live-sessions/{id}` | `/live-session/current` is not called by the frontend **[V]** |
| Brokerage | `GET /brokerage/reports`, `POST /brokerage/refresh`, `GET /brokerage/actions`, `GET /reports/{id}`, `/reports/{id}/content`, `GET`/`POST /reports/{id}/agent-summary`, `POST /brokerage/agent-summaries`, `GET /brokerage/agent-jobs/{id}` | `actions` loads **every** action and filters in Python (`routes.py:2199`) |
| Agents | `GET /smart-news`, `/agent/jobs`, `/agent/costs` | Jobs and costs have no UI |
| Morning | `GET /morning`, `POST /morning/build`, `GET /morning/history` | `/morning/history` is not used by the UI |
| Movers and watchlist | `GET /movers`, `/movers/{ticker_id}`, `GET`/`POST /watchlist`, `DELETE /watchlist/{id}`, `GET /watchlist/search`, `/watchlist/quotes` | |
| Ops | `GET`/`POST /maintenance/retention`, `POST /jobs/run`, `POST /jobs/{step}`, `POST /reference/seed` | Unauthenticated destructive and expensive operations |

### 10.2 API pattern issues [V]

- **Sync work in async handlers:** `generate`, `live_feed`, `feed_stream`, `brokerage_refresh`, `run_all`, `run_step` and `report_content` are `async def` and call synchronous SQLAlchemy, `classify_news_items` (Yahoo plus LiteLLM), `analyze_brokerage_reports` and `build_rankings` directly. They should either be `def` (FastAPI runs those in a threadpool) or use `await asyncio.to_thread(...)`.
- **Inconsistent validation:**
  - `market` is checked against ALL/INDIA/US in some routes (`/feed/live`, `/feed/stream`, `/morning`) but not in `/feed`, `/news`, `/history`, `/brokerage/*` or `/movers`.
  - `range` is checked inside `_range_cutoff`, which raises an `HTTPException` from a helper.
  - These should be `Literal` / `Enum` query types.
- **Inconsistent response contracts:** some routes use `response_model`; others return ad-hoc dicts (`/morning*`, `/live-session*`, agent and job endpoints, `/brokerage/refresh`). The `MorningRunOut` schema exists but isn't used.
- **Duplicated logic:**
  - `_diversify_feed_sources` and `_diversify_news_rows` (`routes.py:579`, `1338`)
  - BUY/SELL word lists in `heuristics.py`, `morning.py` and `brokerage_agent._heuristic_brief`
  - Yahoo symbol mapping in `analytics.yahoo_symbol` and `MoversPanel.yahooSymbol`
  - env loading (×3)
  - the NSE announcement check (Python and TS)
  - keyword matching (Python and TS)
- **Business logic in the routing layer:** Generate selection and scoring, NSE importance, feed diversity, the three-branch news summary assembly (`routes.py:1654-1785`) and watchlist quote shaping all belong in services.
- **Error leakage:** exceptions are echoed to the client (`str(exc)[:240]`). That's acceptable locally but should be generic in a deployed build.

### 10.3 Third-party integrations

| Integration | Purpose | Files | Data flow | Failure handling |
|---|---|---|---|---|
| Google News RSS (≈60 queries) | News and brokerage coverage | `sources.py` | httpx → feedparser → optional article scrape | Logged and skipped; HTTP 429 risk noted in README |
| NSE announcements RSS | Exchange filings | `sources.py` | Same | Same |
| Economic Times RSS | India news | `sources.py` | Same | Same |
| Publisher sites (scrape) | Fill thin RSS bodies | `sources.scrape_article` | Up to 15 per feed, 8 s timeout, **no SSRF guard** | Returns "" |
| Yahoo Finance (yfinance) | Prices, quotes, equity search | `analytics.py`, `quotes.py` | Thread pools with timeouts | `None` / `available=False`. Timeouts don't bound in `analytics.py` (F12) |
| Anthropic | Agent model | `agents/runtime/llm.py` | LangChain | 45 s timeout, 0 retries, fallback |
| Google Gemini | Fallback model | `agents/runtime/llm.py` | LangChain | Same |
| LiteLLM provider | Legacy jobs | `app/llm.py` | Sync completion | Returns `None` → heuristic |
| Firecrawl v2 | Search plus scrape for Generate | `firecrawl_news.py` | Bearer key, semaphore 3, 35 s | Logged; returns [] |
| pgserver | Bundled Postgres | `pg_local.py` | subprocess `initdb` / `pg_ctl` | Logged at startup |

There are no payment, email, analytics or auth providers.

---

## 11. Database and data flow

### 11.1 Schema

```mermaid
erDiagram
  tickers ||--o{ news_signals : "ticker_id"
  news_items ||--o{ news_signals : "CASCADE"
  news_items ||--o| news_views : "CASCADE"
  news_items ||--o| news_agent_summaries : "CASCADE"
  tickers ||--o{ rankings : ""
  brokerage_sources ||--o{ brokerage_reports : ""
  brokerage_reports ||--o{ brokerage_actions : "CASCADE"
  brokerage_reports ||--o| brokerage_summaries : "CASCADE"
  tickers ||--o{ brokerage_actions : ""
  morning_runs ||--o{ morning_items : "CASCADE"
  tickers ||--o{ morning_items : ""
  generations }o..o{ news_items : "item_ids JSON (no FK)"
  generations }o..o{ brokerage_reports : "report_ids JSON (no FK)"
  rankings }o..o{ news_items : "evidence_ids JSON (no FK)"
  morning_items }o..o{ news_items : "evidence_ids JSON (no FK)"
  live_session_snapshots }o..o{ news_items : "item_ids JSON (no FK)"
  watchlist
  pipeline_runs
  agent_jobs
```

### 11.2 Findings

| ID | Finding | Evidence | Label |
|---|---|---|---|
| DB-1 | **No migration tool.** `create_all` plus a hand-maintained `_WANTED_COLUMNS` / `_POSTGRES_TYPES` list of `ALTER TABLE`s. Indexes, constraints and type changes can't be expressed | `db.py:82-170` | V |
| DB-2 | **Relationships stored as JSON id arrays.** No referential integrity, so retention has to load every parent row and rewrite arrays (`retention.prune_references`). "Which batches contained story X?" can't be queried with an index | `models.py` Generation, Ranking, MorningItem, LiveSessionSnapshot | V |
| DB-3 | **Duplicate ticker:** `INFOSYS` (`tickers.py:24`) and `INFY` (`nifty50.py:40`) are both NSE rows with the alias "infosys". Every Infosys story gets two signals, and `INFOSYS.NS` charts fail | | V |
| DB-4 | **Unbounded growth:** `rankings` (+15 rows per Generate or daily run), `brokerage_reports` / `actions` / `summaries`, `pipeline_runs`, `agent_jobs` and `morning_runs` are never pruned | `retention.py` scope | V |
| DB-5 | **Full-table loads on every run:** `store_news_items` loads every `content_hash` (`pipeline.py:119`); `ingest_brokerage` loads every report hash (`:151`); `classify_news_items` loads every signal id (`:264`); `analyze_brokerage_reports` loads **every report and every action** (`:539-547`); `_seen_news_ids` loads every view per request; `generate` and `/news` load every `Generation.item_ids` | | V |
| DB-6 | **Repeated reprocessing:** stories with no ticker match never get a `NewsSignal`, so every classify run re-resolves them (fuzzy matching over every ticker, plus Yahoo search for Firecrawl items). Reports with no extracted action are re-analysed every run, including another LLM call when enabled | `pipeline.py:264-276`, `:543` | V |
| DB-7 | **N+1 queries:** `_feed_from_news` → `news_with_signals` per item; `_evidence_for` 2 queries per evidence id; `/history` → `_generation_out` per batch (3+ queries each); `viewed_history` per item | `routes.py`, `analytics.py:420` | V |
| DB-8 | **Concurrency races:** `batch_no = COUNT+1` with no unique constraint; `content_hash` uniqueness is checked in Python, so two concurrent ingests (SSE tick, Generate, scheduler) can both insert the same hash. The `IntegrityError` then aborts the **whole** batch commit. The `_live_ingest_lock` covers only SSE ticks | `routes.py:1405`, `pipeline.py:117-142` | P |
| DB-9 | **Missing index on the hot expression** `coalesce(published_at, fetched_at)` (and with `market`), which almost every feed query filters and sorts by | `routes.py` many | V |
| DB-10 | **Naive UTC datetimes** (`datetime.utcnow`, deprecated in Python 3.12) mixed with aware conversions; it works because of the careful `UTCModel` serializer | `models.py`, `schemas.py` | V |
| DB-11 | **Tests run against the developer database.** `test_retention.py` uses the real `SessionLocal` and calls `prune_references`, which rewrites JSON lists in real data | `tests/test_retention.py` | V |
| DB-12 | **Long-lived session in SSE.** The `feed_stream` generator uses the request-scoped `db` for the stream's lifetime. Reads open a transaction that stays open through `asyncio.sleep(180)`. With `pool_size=10, max_overflow=20`, about 30 concurrent streams (multiplied by reconnect churn, F9) could exhaust the pool | `routes.py:729-850`, `db.py:69-73` | P |
| DB-13 | **Agent summaries are written twice** (tool, then caller) and the news agent can write onto the wrong story (AI-3) | | V |

### 11.3 Data flow

```mermaid
flowchart LR
  RSS[RSS / GNews / NSE / Firecrawl] -->|ingest| NI[(news_items)]
  NI -->|resolve_tickers + classify| NS[(news_signals)]
  NS -->|build_rankings| RK[(rankings)]
  NS & BA -->|build_morning_list| MR[(morning_runs/items)]
  BRSS[Broker GNews] -->|ingest_brokerage| BR[(brokerage_reports)]
  BR -->|analyze_brokerage_reports| BA[(brokerage_actions)]
  BR -->|brokerage agent| BS[(brokerage_summaries)]
  NI -->|auto summary agent| NAS[(news_agent_summaries)]
  NI -->|Generate select| GEN[(generations.item_ids)]
  NI -->|close| LSS[(live_session_snapshots.item_ids)]
  UIV[User opens story] --> NV[(news_views)]
  RET[retention 7d] -.deletes.-> NI & NS & NV & NAS
  RET -.prunes ids.-> GEN & RK & MR & LSS
```

---

## 12. Code quality, security, performance and testing

### 12.1 Code quality

- **Strengths:**
  - Docstrings explain *why*.
  - Defensive input handling: NUL bytes, SSRF guard, future-cutoff refusal in retention.
  - Strict TypeScript.
  - Pydantic contracts for agents.
  - The UTC serializer.
- **Weaknesses:**
  - Two oversized files, `routes.py` and `App.tsx`.
  - Duplicated helpers (§10.2).
  - Dead code: `demo.py`, `latest_rank_run_id`, `MorningRunOut`, `ALL_FEEDS`, `/news`, `/live-session/current`, `/morning/history` endpoints with no UI, the `newsAgent` alias, `run_latest`.
  - Comments that no longer match the code: "every few seconds" for 180 s, "no tool writes to the application database", the README default model.
  - Two dependencies missing from `requirements.txt`.

### 12.2 Security

| ID | Issue | Files | Impact | Label |
|---|---|---|---|---|
| S-1 | No auth. State-changing POSTs that take only query parameters are "simple requests", so any website can trigger them in the user's browser against `127.0.0.1:8000`: `/brokerage/agent-summaries?force=true&limit=10` (spends Claude credits), `/generate`, `/jobs/run`, `/maintenance/retention` | `routes.py` | Cost abuse, data churn. Browser Private-Network-Access protections vary | P |
| S-2 | Live API keys (Anthropic, Gemini, Firecrawl) sit in `backend/.env` inside a folder described as a "source package" (`PACKAGE_NOTES.txt`). If this folder is zipped and shared, the keys go with it | `backend/.env` | Key leakage. Rotate if this package has been shared | P |
| S-3 | SSRF: scraping follows RSS links and redirects with no private-IP check; `report_content` checks only the first hop | `sources.py:460`, `report_content.py:189` | Internal HTTP GETs | P |
| S-4 | Prompt injection to a write tool (AI-10) | `agents/tools.py:400` | Another report's brief could be overwritten | P |
| S-5 | Postgres `--auth=trust` on 127.0.0.1 | `pg_local.py:init_cluster` | Any local process gets superuser | V (acceptable for local dev; document it) |
| S-6 | Exception text returned to clients | many routes | Information disclosure if deployed | V |
| S-7 | Unbounded caches: `_EQUITY_SEARCH_CACHE`, `_SEARCH_QUOTE_CACHE`, `_quote_cache`, `report_content._locks` | `analytics.py:30`, `quotes.py`, `report_content.py:41` | Memory growth over long uptimes | V |

### 12.3 Performance

| ID | Issue | Evidence | Label |
|---|---|---|---|
| PF-1 | Event-loop blocking (F2) | §5.5 | V |
| PF-2 | `with ThreadPoolExecutor(...)` + `future.result(timeout)`: leaving the `with` block calls `shutdown(wait=True)`, so the caller still waits for the slow call. The 5 s, 18 s and 8 s Yahoo timeouts don't bound latency | `analytics.py:148, 242`, `quotes.py:124` | V |
| PF-3 | N+1 and full-table loads (DB-5, DB-7) | | V |
| PF-4 | SSE reconnect on every keystroke (F9) | `App.tsx:335` | V |
| PF-5 | On load: `movers?limit=50` and `actions?limit=300` fetched on every refresh, whichever tab is open | `App.tsx` `load()` | V |
| PF-6 | Generate does about 50 feeds plus up to 15 article scrapes per feed, sequentially gated (concurrency 5) | `sources.fetch_all` | V |
| PF-7 | Recharts (~34k lines of deps) and `TestPage` are in the main bundle; no code-splitting | `main.tsx` | V |

### 12.4 Testing

- **There are 79 backend unit tests.** They cover heuristics, probability, keywords, ordering, timezone, Nifty, Firecrawl parsing, the agent runtime (model chain, cost), morning scoring and retention.
- **Missing:**
  - API / route tests (`TestClient`): there are none.
  - Generate selection end to end.
  - SSE.
  - Agent save and mapping (would have caught AI-3).
  - Frontend tests: none.
  - E2E: none.
  - CI configuration: none.
- **The DB tests use the developer's real database.** Use a throwaway schema or database (DB-11).

**Critical untested workflows:**

1. Generate (selection, never-repeat, batch numbering)
2. `_unified_feed` per range
3. `news_agent._save_report` mapping
4. brokerage extraction → `is_new_buy` / `is_downgrade_sell` change detection
5. SSE open/close transitions

---

## 13. Recommended architecture

**[R]:** keep the stack (FastAPI, Postgres, React). Don't rewrite. Restructure the boundaries.

```mermaid
flowchart TB
  subgraph Frontend
    FE[features/* + shared/ui + TanStack Query]
  end
  subgraph "API (stateless, auth)"
    RT[routers/: news, generate, history, brokerage, morning, movers, watchlist, agents, ops]
    MW[middleware: auth token / CSRF header, rate limit, error mapper]
  end
  subgraph "Domain services"
    NEWS[news_service: feed query, diversity, NSE rules]
    GENS[generate_service]
    BRK[brokerage_service]
    MOV[ranking_service]
    MORN[morning_service]
    WATCH[market_data_service: Yahoo, caches]
  end
  subgraph "Infrastructure"
    REPO[repositories: SQLAlchemy queries, batch loading]
    ING[ingestion: sources registry + fetchers + SSRF-safe client]
    AI[ai/: registry, router, executor, cache, meter]
  end
  subgraph "Worker process"
    WK[scheduler + job runner: ingest, classify, auto-summary, retention, agent batches]
  end
  DB[(Postgres + Alembic)]
  FE --> MW --> RT --> NEWS & GENS & BRK & MOV & MORN & WATCH
  NEWS & GENS & BRK & MOV & MORN --> REPO --> DB
  GENS & WK --> ING
  BRK & NEWS & WK --> AI
  WK --> REPO
```

**Key boundary decisions:**

1. **Move ingestion, classification and AI work out of request handlers into the worker.** `POST /generate` enqueues a job and returns `202` plus a job id, matching the existing agent-job pattern. The SSE stream only *reads*. One worker owns live polling, so tabs never trigger ingestion.
2. **The scheduler runs in its own process**, so the API can scale to more than one worker without duplicated cron jobs.
3. **`agents/` becomes `backend/app/ai/`.** That removes the two-way `sys.path` coupling. Agent tools call repositories, not `SessionLocal` directly.
4. **Alembic** for the schema. Replace the JSON id arrays with join tables: `generation_items`, `ranking_evidence`, `snapshot_items`.
5. **One `event_type` enum and one `Market` / `Range` `Literal`**, shared by validation, heuristics, AI contracts and the TS types (generate the TS from OpenAPI).

---

## 14. Prioritised findings

| ID | Pri | Issue | Files | Fix | Complexity | Dependencies / risk |
|---|---|---|---|---|---|---|
| F1 / S-1 | **Critical** | No auth; CSRF can trigger paid or destructive POSTs | `routes.py`, `main.py` | Require a custom header (e.g. `X-Desk-Token` from `.env`) on every non-GET request, which forces a CORS preflight. Add a simple bearer token if this is ever exposed | S | Frontend must send the header |
| S-2 | **Critical** (if shared) | Live keys inside the package folder | `backend/.env` | Rotate keys if the folder was shared; keep secrets out of the package; add a packaging script that excludes them | S | — |
| F2 / PF-1 | **Critical** | Blocking work on the event loop | `routes.py` (generate, live_feed, feed_stream, brokerage_refresh, jobs) | Short term: `await asyncio.to_thread(...)` around sync steps, or make handlers `def`. Long term: move to the worker | S → L | Sessions are not thread-safe: give each thread its own session |
| F3 / AI-1 | High | Agent budget never enforced | `agents/deadline.py`, `runtime/llm.py` | Use `contextvars` plus `copy_context().run` in the executor, or pass the deadline to tools through a closure | S | — |
| F4 / AI-2 | High | Timed-out agents keep running; fallback overlaps (double cost) | `runtime/llm.py` | Use `ainvoke` with `asyncio.wait_for` (real cancellation), or a cancellation flag the tools check | M | Depends on F3 |
| F6 / AI-3 / AI-4 | High | Summaries attached to the wrong story; company stored as key points | `news_agent.py:185-237`, `routes.py:1680` | Make the model return `news_id` per brief (the `StoryBrief` contract already has it); drop the `unmatched[0]` fallback; add a `company` column | S | Clean up existing rows (re-summarise) |
| F5 / AI-5 | High | Status and UI report the wrong LLM | `routes.py:1960`, `App.tsx` | Report the agent chain (`build_model_chain`) and per-feature AI availability | S | — |
| F7 / AI-9 | High | Event taxonomy mismatch skews morning and NSE scoring | `heuristics.py`, `morning.py`, `routes.py:420`, `contracts.py` | One `EventType` enum; map old values; add a unit test that every weight key is a valid event | S | Historical signals keep the old names; add a mapping |
| F8 / DB-3 | High | Duplicate Infosys ticker | `tickers.py:24` | Rename to `INFY`; merge rows and signals with a migration | S | Data migration |
| F9 / PF-4 / DB-12 | High | SSE reconnect churn; long-lived DB session in the stream | `App.tsx:278-335`, `routes.py:729` | Debounce or keep the search on the client; open a short session per tick (`with SessionLocal()`) instead of the request-scoped one | S–M | — |
| F10 / DB-5 / DB-7 | High | Full-table loads and N+1 | `routes.py`, `pipeline.py`, `analytics.py` | Batch-load signals for N items in one query; `INSERT … ON CONFLICT DO NOTHING` for hashes; a `processed_at` / `classify_status` column instead of loading every signal id; SQL filters in `/brokerage/actions` | M | Index on `coalesce(published_at, fetched_at)` (DB-9) |
| F11 | High | Stale "Today" stack in localStorage | `App.tsx:54` | Key by exchange-local date; drop old dates; drop ids the server no longer has | S | — |
| DB-6 | High | Endless reprocessing of unmatched stories and reports | `pipeline.py` | Mark items `classified_at` even when there's no ticker; same for reports | S | Migration |
| DB-8 | Medium | Ingest and batch-number races | `pipeline.py:117`, `routes.py:1405` | `ON CONFLICT DO NOTHING`; unique `(market, batch_no)` plus retry | S | Alembic |
| F12 / PF-2 | Medium | Yahoo timeouts don't fire | `analytics.py:148,242`, `quotes.py:124` | Use a module-level pool (as `quotes._QUOTE_POOL` already does) with no `with` | S | — |
| AI-6 | Medium | Deep agent used for single-shot summaries | `news_agent.py` | `with_structured_output` call; keep deepagents for brokerage | M | Re-check quality |
| AI-7 / AI-13 | Medium | No cost metering for auto summaries; no concurrency cap | `auto_summary.py`, `routes.py` | Record usage per run; a semaphore on agent endpoints; daily budget guard | S | — |
| AI-10 / S-4 | Medium | Write tool takes any `report_id` | `agents/tools.py:400` | Bind `report_id` in a closure per run, or remove the tool and save only from the caller | S | — |
| S-3 / AI-11 | Medium | SSRF through redirects and scraping | `sources.py`, `report_content.py` | A shared safe HTTP client that checks the IP on every redirect | S | — |
| DB-1 / DB-2 | Medium | No migrations; JSON relationships | `db.py`, `models.py` | Adopt Alembic; move to join tables | L | Retention rewrite becomes simpler |
| DB-4 | Medium | Unbounded tables | `retention.py` | Retain the last N ranking runs and 90 days of brokerage data; prune jobs | S | — |
| FE-1 | Medium | God component and prop drilling | `App.tsx`, `NewsFeedPanel.tsx` | Feature split plus TanStack Query (§8.3) | L | Do after F9 and F11 |
| FE-2 / A11y | Medium | Modals lack focus trap, Escape and roles; row clicks | components | Shared `Modal` / `Drawer` primitives | M | — |
| UX-1 | Medium | Splash gate on every load; `aria-hidden` app | `App.tsx:741-774` | Once per session; remove `aria-hidden` | S | — |
| UX-2 | Medium | Briefing and preference bar push the feed down on every tab | `App.tsx` | Home tab or collapsible; preference popover | S | — |
| UX-3 | Medium | Mislabelled copy ("Tracked items", "15 s", "Updated continuously", Generate count hint) | `SummaryStrip.tsx`, `NewsFeedPanel.tsx`, README | Fix the copy | S | — |
| UX-4 | Medium | "Generate brief" returns the same template when no LLM is available | `NewsDetailModal`, `analytics.brief_reasoning` | Route to the agent, or hide the button | S | AI consolidation |
| Q-1 | Medium | Missing `langchain-anthropic` and `python-dotenv` in requirements | `requirements.txt` | Add pinned versions | S | — |
| Q-2 | Medium | Tests hit the developer database | `tests/test_retention.py` | Test database fixture | S | — |
| Q-3 | Low | Dead code (demo, unused endpoints and schemas, `ALL_FEEDS`, `latest_rank_run_id`) | various | Remove or wire up | S | — |
| Q-4 | Low | Env loading and helpers duplicated | services, agents | One `config` module | S | — |
| UI-1 | Low | 24 font sizes, 98 hard-coded colours | `styles.css` | Tokens and a type scale | M | — |
| PF-7 | Low | No code-splitting | `main.tsx` | `React.lazy` for TestPage, the modals and Recharts | S | — |
| S-7 | Low | Unbounded in-memory caches | `analytics.py`, `report_content.py` | TTL plus a size cap (e.g. `cachetools.TTLCache`) | S | — |

---

## 15. Implementation roadmap

The order follows the dependencies: safety and correctness first, then the structure that later work builds on.

**Phase 1 — Critical fixes and stabilisation (about 1 week)**

- F1 CSRF token header.
- Rotate keys if shared (S-2).
- F2: wrap sync work in `to_thread` / make handlers `def`.
- F3 and F4 agent deadline and cancellation.
- F6 agent `news_id` mapping.
- F5 status.
- F8 Infosys.
- F7 single event enum with a mapping.
- F11 date-keyed Today stack.
- F12 Yahoo pool.
- Q-1 requirements.
- Q-2 test database.
- Add route tests for `/feed`, `/generate` and `/news/{id}/summary`, and a unit test for `_save_report`.

**Phase 2 — Architecture and module restructuring (2–3 weeks)**

- Adopt Alembic and capture the current schema as the baseline.
- Split `routes.py` into routers plus services; extract repositories with batch loading (fixes most of F10).
- Move `agents/` into `backend/app/ai/`; one config; one executor; usage metering for every call.
- Move the scheduler and ingestion into a worker process; Generate becomes a job (`202` plus polling, reusing the `agent_jobs` pattern).

**Phase 3 — Frontend and UI/UX (2–3 weeks, can overlap Phase 2 after the API contracts settle)**

- TanStack Query; split `App.tsx` by feature; `useLiveStream` with debounced parameters.
- Shared `Modal`, `Drawer`, `Button`, `Chip` and `Table` primitives with accessibility built in; design tokens and a type scale.
- IA changes: splash once per session, a Home/briefing tab, preference popover, one story drawer, split Watchlist and Movers, a header job tray with cost.
- Fix the misleading copy.

**Phase 4 — Backend and database optimisation (1–2 weeks)**

- Join tables replacing JSON id arrays; simplify retention.
- `ON CONFLICT` ingestion; `classified_at` flags; expression indexes; retention for rankings and brokerage data.
- SSRF-safe shared HTTP client; bounded caches.

**Phase 5 — AI/LLM optimisation (1–2 weeks)**

- Retire LiteLLM: classification, ranking rationale, brokerage extraction, detail brief and preference parsing move to typed jobs on the shared executor (batched classification with `ClassifyStoriesResult`, preference with `NewsFilterSpec`).
- Plain structured-output calls for single-shot jobs; keep deepagents for brokerage.
- Result caching by content hash; daily budget guard; cost UI.
- Verify `CLAUDE_MODEL` and update the README model documentation.

**Phase 6 — Performance, testing and quality (ongoing)**

- Playwright E2E for the core journeys: open the app, read news, Generate, open a report brief.
- Load test SSE with 20 tabs.
- Bundle splitting.
- CI (pytest, `tsc -b`, lint).
- Remove dead code.

---

## 16. Areas requiring further investigation

1. **[?]** Whether `anthropic:claude-sonnet-5` resolves. Check `brokerage_summaries.model` / `status` distribution and the backend logs.
2. **[?]** The actual FastAPI version installed, and whether the request-scoped session in `/feed/stream` has already been closed before the generator runs. Either way the stream reuses a closed `Session` that reopens transactions; confirm the pool behaviour under 20+ streams.
3. **[?]** Real query counts and latency for `/feed?range=today` (limit 0 → up to 1,000 items) and `/movers?limit=50` on production-sized data. Turn on `echo` or `pg_stat_statements`.
4. **[?]** Whether the Today stack's stale-id cards actually produce 404s after retention (likely; confirm in the UI).
5. **[?]** Google News HTTP 429 frequency under the Generate fan-out (about 50 feeds).
6. **[?]** Whether `deepagents` 0.7 runs tools in the agent thread or in a separate executor. This doesn't change the F3 conclusion, but it affects the fix.
