from __future__ import annotations

import asyncio
import threading
import json
import re
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from .analytics import (
    headline_subject,
    news_with_signals,
    resolve_equity,
    stock_summary,
)
from .agent_jobs import (
    cost_summary as agent_cost_summary,
    list_jobs as list_agent_jobs,
)
from .brokers import allowed_broker
from .brokerage_agent_service import (
    BrokerageAgentError,
    get_cached_summary as get_cached_brokerage_summary,
    run_report as run_brokerage_agent_report,
)
from .live_session import (
    get_snapshot,
    list_snapshots,
    save_snapshot,
    session_start,
    snapshot_header,
)
from .retention import retention_status, run_retention
from .db import SessionLocal, get_db
from .llm import ai_available, ai_model_label
from .news_assistant import ask as assistant_ask, search_stocks, stock_news
from .news_assistant import filter_items, focus_feeds, parse_focus
from . import news_poller, tracked_news
from .outlook import company_outlook
from .story_summary import summarise_full
from . import prediction
from .research.changes import rating_changes
from .research.recent import describe, rating_label, recent_calls, target_move
from .article_text import read_now as read_article_now
from .filings import is_filing
from .firecrawl_client import available as article_search_available
from . import feed_cache
from .intraday import opening_range
from .price_history import PERIODS, price_history
from .market_session import ET, IST, market_context, session_open_utc
from .probability import impact_of, impact_rank
from .quotes import display_ticker, market_for, quotes_for, search_equities
from .models import (
    BrokerageAction,
    BrokerageReport,
    BrokerageSource,
    MorningItem,
    MorningRun,
    NewsItem,
    NewsSignal,
    NewsView,
    PipelineRun,
    Ranking,
    Ticker,
    WatchlistItem,
)
from .pipeline import (
    analyze_brokerage_reports,
    build_rankings,
    classify_news_items,
    label_pending,
    ingest_brokerage,
    ingest_news,
    run_pipeline_async,
    signal_for,
    seed_reference_data,
)
from .schemas import (
    NewsStoryOut,
    OpeningRangeOut,
    PriceHistoryOut,
    StockAnalysisIn,
    StockOutlookOut,
    AssistantAskIn,
    StockNewsIn,
    BrokerageReportOut,
    CallOut,
    EvidenceOut,
    FeedItemOut,
    HeadlineOut,
    MoverOut,
    NewsOut,
    NewsSummaryOut,
    NewsTickerOut,
    SourceOut,
    StatusOut,
    SummaryOut,
    TickerOut,
    ViewedNewsOut,
    WatchlistIn,
    WatchlistItemOut,
    WatchlistQuoteOut,
    WatchlistSearchOut,
)
from .report_content import fetch_report_text
from .smart_news_service import SmartNewsError, run_smart_news
from .sources import (
    exchanges_only,
    preference_feeds,
    TRUSTED_INDIA_PUBLISHER_MARKERS,
)
from .tickers import resolve_tickers

router = APIRouter(prefix="/api")


@router.get("/health")
def health():
    return {"status": "ok"}


@router.get("/smart-news")
async def smart_news(
    limit: int = Query(3, ge=1, le=10),
    market: str = Query("ALL"),
):
    """Run the deepagents news agent over the newest stored articles.

    The agent de-duplicates headlines, extracts a ticker, scores sentiment and
    writes a two-sentence summary. It needs a Gemini key in ``.env.local``.
    """
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(run_smart_news, limit, market), timeout=180
        )
    except asyncio.TimeoutError as exc:
        raise HTTPException(
            504, "The news agent took too long. Try again or analyse fewer articles."
        ) from exc
    except SmartNewsError as exc:
        raise HTTPException(503, str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - keep the API contract readable
        raise HTTPException(502, f"News agent error: {str(exc)[:240]}") from exc


def _local_midnight_utc(zone) -> datetime:
    """Midnight in an exchange timezone, expressed as naive UTC for the DB."""
    start = datetime.now(zone).replace(hour=0, minute=0, second=0, microsecond=0)
    return start.astimezone(timezone.utc).replace(tzinfo=None)


def _range_cutoff(value: str, market: str = "ALL") -> datetime:
    """Start of the selected window.

    "Today" is exchange-local, so India's today begins at IST midnight and US
    today at ET midnight. All markets uses the earlier of the two so no live
    story from either market is dropped.
    """
    now = datetime.utcnow()
    if value == "today":
        key = (market or "ALL").upper()
        if key == "INDIA":
            return _local_midnight_utc(IST)
        if key == "US":
            return _local_midnight_utc(ET)
        return min(_local_midnight_utc(IST), _local_midnight_utc(ET))
    if value == "session":
        return session_open_utc(market)
    days = {"1d": 1, "3d": 3, "7d": 7}.get(value)
    if days is None:
        raise HTTPException(400, "range must be today, session, 1d, 3d or 7d")
    return now - timedelta(days=days)


def _news_out(item: NewsItem, db: Session) -> NewsOut:
    signals = news_with_signals(db, item)
    brief = ""
    if signals:
        brief = signals[0]["reasoning"].split(". ", 1)[0][:240]
    if not brief:
        brief = item.body[:220] or item.title[:220]
    # Some feeds (notably NSE announcements) omit a date. Fall back to the
    # ingestion time so the card still shows a real, current timestamp instead
    # of a blank dash.
    return NewsOut(
        id=item.id, title=item.title, url=item.url, source_name=item.source_name,
        published_at=item.published_at or item.fetched_at, market=item.market, brief=brief,
        is_demo=item.is_demo, tickers=[NewsTickerOut(**s) for s in signals],
    )


def _impact(tickers: list[NewsTickerOut]) -> str:
    """Strongest AI-rated impact among a story's stocks ("" = not rated yet)."""
    return impact_of([{"materiality": t.impact} for t in tickers])


def _seen_news_ids(db: Session) -> set[int]:
    """Stories the user has actually opened.

    The badge means "I have read this", so it is based on the news_views table,
    not on whether a story merely appeared in an earlier batch.
    """
    return set(int(i) for i in db.execute(select(NewsView.news_item_id)).scalars().all())


def _feed_from_news(item: NewsItem, db: Session, seen: bool = False) -> FeedItemOut:
    out = _news_out(item, db)
    return FeedItemOut(
        id=out.id, kind="news", title=out.title, url=out.url, source_name=out.source_name,
        published_at=out.published_at, market=out.market, brief=out.brief,
        is_demo=out.is_demo, seen=seen, tickers=out.tickers,
        impact=_impact(out.tickers),
        ai_pending=item.ai_checked_at is None,
    )


def _report_out(report: BrokerageReport) -> BrokerageReportOut:
    source = report.source
    return BrokerageReportOut(
        id=report.id,
        broker=(source.name.removesuffix(" (priority)") if source else "Brokerage desk"),
        market=source.market if source else "ALL",
        title=report.title, url=report.url, summary=report.summary,
        published_at=report.published_at,
        priority=source.priority if source else 3,
        website=source.website if source else "",
    )



def _parse_keywords(raw: str) -> list[str]:
    """Parse the selected category filter into compact, case-insensitive terms.

    The UI sends category names such as ``Buyback,Earnings,MoU``. Spaces and
    punctuation are dropped so "block deal", "Blockdeal" and "block-deal"
    all match the same story text.
    """
    terms: list[str] = []
    for chunk in (raw or "").split(","):
        compact = "".join(re.findall(r"[a-z0-9]+", chunk.lower()))
        if len(compact) < 2 or compact in terms:
            continue
        terms.append(compact)
    return terms[:200]


def _keywords_match(item: FeedItemOut, terms: list[str]) -> bool:
    """True when any selected category appears at a word start in the item.

    Matching token starts (rather than raw substrings) keeps short acronyms such
    as PLI, IPO or NCD from firing on unrelated words like "compliance".
    """
    text = " ".join([
        item.title, item.brief, item.source_name,
        *[f"{t.symbol} {t.company_name} {t.event_type}" for t in item.tickers],
    ]).lower()
    tokens = re.findall(r"[a-z0-9]+", text)
    parts = set(tokens)
    parts.update(a + b for a, b in zip(tokens, tokens[1:]))
    for raw in terms:
        # Accept both raw category names ("Block deal") and pre-compacted terms.
        term = "".join(re.findall(r"[a-z0-9]+", raw.lower()))
        if len(term) < 2:
            continue
        if len(term) <= 3:
            if term in parts:
                return True
        elif any(part.startswith(term) for part in parts):
            return True
    return False


def _matches(
    item: FeedItemOut, q: str, event_type: str, keywords: list[str] | None = None
) -> bool:
    if q.strip():
        blob = " ".join([
            item.title, item.brief, item.source_name,
            *[f"{t.symbol} {t.company_name} {t.event_type}" for t in item.tickers],
        ]).lower()
        if q.strip().lower() not in blob:
            return False
    if event_type and event_type != "all":
        if not any(t.event_type == event_type for t in item.tickers):
            return False
    if keywords and not _keywords_match(item, keywords):
        return False
    return True


def _sort_feed(items: list[FeedItemOut]) -> list[FeedItemOut]:
    """Strictly newest first; broker priority only breaks identical timestamps."""
    return sorted(
        items,
        key=lambda i: (i.published_at or datetime.min, i.priority),
        reverse=True,
    )


def _forward_order(items: list[FeedItemOut]) -> list[FeedItemOut]:
    """Oldest -> newest so a saved batch reads forward in time."""
    return sorted(
        items,
        key=lambda i: (i.published_at is None, i.published_at or datetime.min, i.priority),
    )


def _exchange_zone(market: str):
    """India stories use IST, everything else uses US Eastern."""
    return IST if (market or "").upper() == "INDIA" else ET


def _local_stamp(value: datetime, market: str) -> datetime:
    """Convert a stored naive-UTC datetime into the story's exchange timezone."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(_exchange_zone(market))


def _day_label(value: datetime, market: str = "ALL") -> str:
    zone = _exchange_zone(market)
    day = _local_stamp(value, market).date()
    today = datetime.now(zone).date()
    if day == today:
        return "Today"
    if day == today - timedelta(days=1):
        return "Yesterday"
    return day.strftime("%a %d %b")



def _ordered_for_range(items: list[FeedItemOut], range_value: str) -> list[FeedItemOut]:
    """Today and Live session read newest first; 24h/3d/7d start oldest.

    The 24-hour view intentionally runs forward in time (oldest story first,
    newest at the bottom), matching the 3-day and 7-day windows.
    """
    if range_value in ("1d", "3d", "7d"):
        return _forward_order(items)
    return _sort_feed(items)


IMPORTANT_EVENT_TYPES = {
    "order_win", "earnings", "guidance", "merger", "acquisition", "buyback",
    "dividend", "fundraise", "policy", "management", "bonus", "split",
}
IMPORTANT_TITLE_TERMS = (
    "results", "order", "contract", "acquisition", "merger", "buyback", "dividend",
    "bonus", "stock split", "rights issue", "approval", "agreement", "mou",
    "fund raise", "fundraise", "qip", "stake", "appointment", "resignation",
    "credit rating", "expansion", "capex", "joint venture",
)
ROUTINE_TITLE_TERMS = (
    "annual general meeting", "agm", "shareholding pattern", "compliance",
    "investor presentation", "analyst meet", "newspaper publication",
    "trading window", "loss of share certificate", "duplicate",
    "notice of shareholders", "book closure", "record date",
)


def _is_nse_announcement(item: FeedItemOut) -> bool:
    source = (item.source_name or "").lower()
    return "nse" in source and "announcement" in source


def _includes_nse(range_value: str) -> bool:
    """With exchange-only news, filings are the news and show in every window.
    Mixed with publishers, they appear only in Live session."""
    return exchanges_only() or range_value == "session"


def _nse_importance(item: FeedItemOut) -> int:
    """Simple, reviewable importance score for exchange filings."""
    score = 0
    for ticker in item.tickers:
        score += 3 if ticker.materiality == "high" else 2
        if ticker.event_type in IMPORTANT_EVENT_TYPES:
            score += 2
    # NSE filing titles are often just the company name, so also scan the brief
    # (the filing snippet) to tell an order win from a routine AGM notice.
    text = f"{item.title or ''} {item.brief or ''}".lower()
    score += sum(1 for term in IMPORTANT_TITLE_TERMS if term in text)
    score -= sum(2 for term in ROUTINE_TITLE_TERMS if term in text)
    return score



def _snapshot_items(db: Session, market: str, limit: int = 100) -> list[FeedItemOut]:
    """Stories in the session being saved, regardless of the current range."""
    key = market.upper()
    opened = session_start(key)
    effective = func.coalesce(NewsItem.published_at, NewsItem.fetched_at)
    stmt = select(NewsItem).where(
        effective >= opened, NewsItem.is_demo.is_(False)
    )
    if key != "ALL":
        stmt = stmt.where(NewsItem.market == key)
    rows = list(db.execute(
        stmt.order_by(effective.desc()).limit(max(1, min(limit, 200)))
    ).scalars().all())
    seen = _seen_news_ids(db)
    return [_feed_from_news(row, db, seen=row.id in seen) for row in rows]


def _open_market_names() -> set[str]:
    ctx = market_context()
    return {name for name in ("INDIA", "US") if ctx[name.lower()]["open"]}


def _section(db: Session, view: str, client: str, focus: str) -> tuple[dict | None, bool, bool]:
    """Resolve a News section to (focus, empty, fetch_focus_feeds).

    Generic news uses the optional ad-hoc focus. Tracked and Preferred use the
    Watchlist / the browser's preferred stocks; with no stocks they are empty.
    Their coverage is fetched by a scheduled job, not by every open stream.
    """
    view = (view or "generic").strip().lower()
    if view not in tracked_news.VIEWS:
        raise HTTPException(400, "view must be generic, tracked or preferred")
    stock_view, spec = tracked_news.view_focus(db, view, client)
    if stock_view:
        if spec is not None:
            spec = {**spec, "newest_first": True, "strict": True}  # latest first; only stories about the stock
        return spec, spec is None, False
    return parse_focus(focus), False, True


def _unified_feed(
    db: Session, range_value: str, limit: int, market: str, q: str,
    event_type: str, keywords: str = "",
    only_open: bool = False, focus: dict | None = None,
) -> list[FeedItemOut]:
    """The feed, served from a few-second cache shared by every tab (see feed_cache)."""
    key = feed_cache.make_key(
        range_value, limit, market.upper(), q.strip(), event_type, keywords, only_open,
        (focus or {}).get("companies"), (focus or {}).get("topics"), (focus or {}).get("publishers"),
        bool((focus or {}).get("newest_first")), bool((focus or {}).get("strict")),
    )
    hit = feed_cache.get(key)
    if hit is not None:
        return hit
    with feed_cache.building(key):
        hit = feed_cache.get(key)  # built while this request waited
        if hit is not None:
            return hit
        items = _build_feed(db, range_value, limit, market, q, event_type, keywords, only_open, focus)
        feed_cache.put(key, items)
    return items


def _build_feed(
    db: Session, range_value: str, limit: int, market: str, q: str,
    event_type: str, keywords: str = "",
    only_open: bool = False, focus: dict | None = None,
) -> list[FeedItemOut]:
    """Stock news only (no brokerage reports) for the selected window.

    Brokerage reports live only in the brokerage section (/brokerage/reports)
    and the Brokerage desk panel, never mixed into the stock news feed.
    Today and Live session are ranked newest first. 24 hours, 3 days and 7 days
    read forward in time and always end at the latest story. Selected category keywords are OR-matched against each item.
    """
    # ``limit=0`` means "no cap": Today and Live session show every stored story
    # in their window. A hard ceiling keeps a single request bounded.
    if limit <= 0:
        limit = 1000
    open_markets = _open_market_names() if only_open else set()
    if only_open:
        if not open_markets:
            return []
        if market.upper() != "ALL" and market.upper() not in open_markets:
            return []

    cutoff = _range_cutoff(range_value, market)
    effective = func.coalesce(NewsItem.published_at, NewsItem.fetched_at)
    newest_first = range_value in ("today", "session") or bool((focus or {}).get("newest_first"))
    terms = _parse_keywords(keywords)

    stmt = select(NewsItem).where(effective >= cutoff, NewsItem.is_demo.is_(False))
    if market.upper() != "ALL":
        stmt = stmt.where(NewsItem.market == market.upper())
    # Every window keeps its newest stories when it has more than fit; 24h/3d/7d
    # only change the reading order. A search or filter looks at the whole window.
    filtering = bool(q.strip() or event_type != "all" or terms)
    stmt = stmt.order_by(effective.desc())
    if focus:
        # Read a wide pool, keep only stories about the focus (one cheap text
        # pass), and build cards only for those.
        rows = db.execute(stmt.limit(4000)).scalars().all()
        news_rows = filter_items(db, list(rows), focus)
    else:
        news_rows = list(db.execute(stmt.limit(4000 if filtering else limit * 5)).scalars().all())
    # Consider the whole fetched pool before applying publisher diversity. A
    # smaller pre-slice can let one prolific feed (especially exchange filings)
    # crowd out other publishers before the diversity pass gets a chance.
    seen_ids = _seen_news_ids(db)
    items = [_feed_from_news(i, db, seen=i.id in seen_ids) for i in news_rows]
    if only_open and market.upper() == "ALL":
        # Only the markets that are actually open belong in a live view.
        items = [item for item in items if item.market in open_markets]
    if not _includes_nse(range_value):
        # All stock news (Today, 24h, 3d, 7d) carries company stories only.
        # Exchange filings are read in Live session.
        items = [item for item in items if not _is_nse_announcement(item)]

    newest = _sort_feed(_drop_duplicate_titles([i for i in items if _matches(i, q, event_type, terms)]))
    return _ordered_for_range(
        _diversify_feed_sources(newest, limit), "today" if newest_first else range_value,
    )


_TITLE_TAIL = re.compile(r"\s+[-|–—]\s+[^-|–—]{2,60}$")


def _title_key(title: str) -> str:
    """'Infosys wins deal - Moneycontrol' and 'Infosys wins deal | ET' share one key."""
    text = _TITLE_TAIL.sub("", title or "").casefold()
    return " ".join(re.findall(r"[a-z0-9]+", text))


def _drop_duplicate_titles(items: list[FeedItemOut]) -> list[FeedItemOut]:
    """The same story reached through several searches or publishers appears once:
    the copy linked to stocks wins, then the newest."""
    best: dict[str, int] = {}
    for index, item in enumerate(items):
        key = _title_key(item.title)
        if len(key) < 12:
            continue
        held = best.get(key)
        if held is None:
            best[key] = index
            continue
        current = items[held]
        if (len(item.tickers), str(item.published_at or "")) > (len(current.tickers), str(current.published_at or "")):
            best[key] = index
    keep = set(best.values())
    return [item for index, item in enumerate(items) if index in keep or len(_title_key(item.title)) < 12]


def _diversify_feed_sources(items: list[FeedItemOut], limit: int) -> list[FeedItemOut]:
    """Prefer a mix of publishers, then fill remaining slots chronologically."""
    if limit <= 1:
        return items[:limit]
    per_source_cap = max(2, (limit + 3) // 4)
    counts: dict[str, int] = {}
    selected_indices: list[int] = []
    selected = set()
    india_only = bool(items) and all(item.market == "INDIA" for item in items)
    trusted_target = (limit * 3 + 3) // 4 if india_only else 0
    trusted_count = 0

    if trusted_target:
        for index, item in enumerate(items):
            source = (item.source_name or "Unknown").strip().casefold()
            if not any(marker in source for marker in TRUSTED_INDIA_PUBLISHER_MARKERS):
                continue
            if counts.get(source, 0) >= per_source_cap:
                continue
            selected_indices.append(index)
            selected.add(index)
            counts[source] = counts.get(source, 0) + 1
            trusted_count += 1
            if trusted_count >= trusted_target:
                break

    for index, item in enumerate(items):
        if index in selected:
            continue
        source = (item.source_name or "Unknown").strip().casefold()
        if counts.get(source, 0) < per_source_cap:
            selected_indices.append(index)
            selected.add(index)
            counts[source] = counts.get(source, 0) + 1
    if len(selected_indices) < limit:
        selected_indices.extend(
            index for index in range(len(items))
            if index not in selected and len(selected_indices) < limit
        )
    selected_indices.sort()
    return [items[index] for index in selected_indices[:limit]]


@router.get("/feed", response_model=list[FeedItemOut])
def unified_feed(
    range: str = Query("today"),
    limit: int = Query(30, ge=0, le=1000),
    market: str = Query("ALL"),
    q: str = Query(""),
    event_type: str = Query("all"),
    keywords: str = Query(""),
    focus: str = Query("", max_length=4000),
    view: str = Query("generic"),
    client: str = Query("", max_length=64),
    db: Session = Depends(get_db),
):
    """Stock news for the selected window and News section."""
    focus_spec, empty, _ = _section(db, view, client, focus)
    if empty:
        return []
    return _unified_feed(
        db, range, limit, market, q, event_type, keywords, focus=focus_spec,
    )


@router.post("/feed/live", response_model=list[FeedItemOut])
async def live_feed(
    range: str = Query("today"),
    limit: int = Query(30, ge=0, le=1000),
    market: str = Query("ALL"),
    q: str = Query(""),
    event_type: str = Query("all"),
    keywords: str = Query(""),
    preference: str = Query("", max_length=400),
    focus: str = Query("", max_length=4000),
    view: str = Query("generic"),
    client: str = Query("", max_length=64),
    db: Session = Depends(get_db),
):
    """Manual live refresh.

    Only the **Live session** window is session-gated. Today, 24 hours, 3 days
    and 7 days keep showing stored news even when the exchange is closed.
    """
    market = market.upper()
    if market not in ("ALL", "INDIA", "US"):
        raise HTTPException(400, "market must be ALL, INDIA or US")

    focus_spec, empty, fetch_focus = _section(db, view, client, focus)
    if empty:
        return []
    ctx = market_context()
    market_open = (
        bool(ctx["india"]["open"] or ctx["us"]["open"]) if market == "ALL"
        else bool(ctx[market.lower()]["open"])
    )
    session_only = range.strip().lower() == "session"

    if session_only and not market_open:
        raise HTTPException(
            409,
            "Market is closed. Live session news starts when India or the US opens.",
        )

    # Poll every source of this market now (the poller also runs on its own
    # every few seconds; this only skips the wait). New stories are labelled in
    # the background and reach the page through the live stream.
    await asyncio.to_thread(news_poller.poll, market, True)
    extra = list(await preference_feeds(preference, market))
    if fetch_focus and focus_spec:
        extra.extend(focus_feeds(focus_spec, market))
    if extra:
        inserted = await ingest_news(db, extra)
        if inserted.get("inserted_ids"):
            await asyncio.to_thread(label_pending, inserted["inserted_ids"], 24)

    return _unified_feed(
        db, range, limit, market, q, event_type, keywords,
        only_open=session_only, focus=focus_spec,
    )


LIVE_POLL_SECONDS = 180


async def _sleep_until_feed_changes(request: Request, seconds: int, step: float = 2.0) -> None:
    """Sleep up to ``seconds``, but wake at once when new stories or labels land
    (so a background fetch shows up in the open page within a couple of seconds)
    or when the browser has gone away."""
    seen = feed_cache.version()
    waited = 0.0
    while waited < seconds:
        await asyncio.sleep(step)
        waited += step
        if feed_cache.version() != seen or await request.is_disconnected():
            return
_live_ingest_lock = asyncio.Lock()
_live_last_tick: dict[str, int] = {}


def _session_state(market: str) -> dict:
    """Open/closed state for the stream, for the selected market."""
    ctx = market_context()
    india_open = bool(ctx["india"]["open"])
    us_open = bool(ctx["us"]["open"])
    if market == "ALL":
        is_open = india_open or us_open
        label = "All markets are open" if is_open else "All markets are closed"
    elif market == "INDIA":
        is_open = india_open
        label = str(ctx["india"]["label"])
    else:
        is_open = us_open
        label = str(ctx["us"]["label"])
    return {
        "market": market,
        "open": is_open,
        "india_open": india_open,
        "us_open": us_open,
        "label": label,
        "india_label": str(ctx["india"]["label"]),
        "us_label": str(ctx["us"]["label"]),
    }


def _feed_key(items: list[FeedItemOut]) -> tuple:
    """Changes when a story is added or when the AI finishes labelling one."""
    return tuple((i.id, i.impact, len(i.tickers), i.ai_pending) for i in items)


def _sse(event: str, payload) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, default=str)}\n\n"


@router.get("/feed/stream")
async def feed_stream(
    request: Request,
    range: str = Query("today"),
    limit: int = Query(30, ge=0, le=1000),
    market: str = Query("ALL"),
    q: str = Query(""),
    event_type: str = Query("all"),
    keywords: str = Query(""),
    preference: str = Query("", max_length=400),
    focus: str = Query("", max_length=4000),
    view: str = Query("generic"),
    client: str = Query("", max_length=64),
    db: Session = Depends(get_db),
):
    """Server-sent event stream: push a new feed the moment stories land.

    The browser holds one connection and never polls on a timer. While the
    selected market is open the server ingests a small rotating slice of the
    public feeds every few seconds and pushes the unified feed whenever the
    story list changes. When the selected market is closed the stream reports
    that state and stays connected, so the feed starts by itself at the open.
    """
    market = market.upper()
    if market not in ("ALL", "INDIA", "US"):
        raise HTTPException(400, "market must be ALL, INDIA or US")

    session_only = range.strip().lower() == "session"
    focus_spec, empty, fetch_focus = _section(db, view, client, focus)

    def feed_now(only_open: bool) -> list[FeedItemOut]:
        if empty:
            return []
        return _unified_feed(
            db, range, limit, market, q, event_type, keywords,
            only_open=only_open, focus=focus_spec,
        )

    async def events():
        last_key: tuple[int, ...] | None = None
        state = _session_state(market)
        was_open = bool(state["open"])
        yield _sse("state", state)
        # Only the Live session window is blank while the market is closed.
        # Today and the longer ranges keep showing stored news.
        if not state["open"] and session_only:
            items = []
        else:
            items = feed_now(session_only)
        last_key = _feed_key(items)
        yield _sse("feed", [i.model_dump(mode="json") for i in items])

        while True:
            if await request.is_disconnected():
                break
            state = _session_state(market)
            yield _sse("state", state)
            if state["open"]:
                was_open = True
                tick = int(datetime.utcnow().timestamp() // LIVE_POLL_SECONDS)
                try:
                    # The news poller fetches every source on the server; this
                    # stream only adds an ad-hoc preference/focus search.
                    focus_tag = (focus_spec or {}).get("label", "") if fetch_focus else ""
                    key = f"{market}:{focus_tag}:{preference}"
                    if (preference or (fetch_focus and focus_spec)) and _live_last_tick.get(key) != tick:
                        async with _live_ingest_lock:
                            feeds = list(await preference_feeds(preference, market))
                            if fetch_focus and focus_spec:
                                feeds.extend(focus_feeds(focus_spec, market))
                            result = await ingest_news(db, feeds)
                            if result.get("inserted_ids"):
                                await asyncio.to_thread(
                                    label_pending, result["inserted_ids"], 24,
                                )
                            _live_last_tick[key] = tick
                    items = feed_now(session_only)
                    key = _feed_key(items)
                    if key != last_key:
                        last_key = key
                        yield _sse("feed", [i.model_dump(mode="json") for i in items])
                    else:
                        yield _sse("ping", {"at": datetime.utcnow().isoformat(timespec="seconds")})
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # keep the stream alive through feed errors
                    db.rollback()
                    yield _sse("warning", {"message": str(exc)[:200]})
            else:
                # Save the finished session once, whichever range is on screen.
                if was_open:
                    was_open = False
                    try:
                        save_snapshot(
                            db, market, _snapshot_items(db, market),
                            opened_at=session_start(market),
                        )
                    except Exception:  # never break the stream
                        db.rollback()
                    if session_only:
                        last_key = ()
                        yield _sse("feed", [])
                if not session_only:
                    # Historical windows keep showing stored news after hours.
                    items = feed_now(False)
                    key = _feed_key(items)
                    if key != last_key:
                        last_key = key
                        yield _sse("feed", [i.model_dump(mode="json") for i in items])
                yield _sse("ping", {
                    "at": datetime.utcnow().isoformat(timespec="seconds"),
                    "paused": True,
                })
            await _sleep_until_feed_changes(request, LIVE_POLL_SECONDS)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/live-session/snapshot")
def save_live_session(
    market: str = Query("ALL"),
    force: bool = Query(False),
    db: Session = Depends(get_db),
):
    """Freeze the current (or most recent) session into a saved snapshot."""
    market = market.upper()
    if market not in ("ALL", "INDIA", "US"):
        raise HTTPException(400, "market must be ALL, INDIA or US")
    items = _snapshot_items(db, market)
    row, created = save_snapshot(
        db, market, items, opened_at=session_start(market), force=force
    )
    if not row:
        return {"saved": False, "items": 0, "message": "No live-session stories to save yet."}
    return {"saved": True, "created": created, **snapshot_header(row)}


@router.get("/live-session/current")
def live_session_current(
    market: str = Query("ALL"),
    db: Session = Depends(get_db),
):
    """Live stories when open; a closed notice plus the latest saved session when shut."""
    market = market.upper()
    if market not in ("ALL", "INDIA", "US"):
        raise HTTPException(400, "market must be ALL, INDIA or US")
    ctx = market_context()
    is_open = (
        bool(ctx["india"]["open"] or ctx["us"]["open"]) if market == "ALL"
        else bool(ctx[market.lower()]["open"])
    )
    if not is_open:
        latest = list_snapshots(db, market, 1)
        return {
            "market": market,
            "open": False,
            "items": [],
            "message": "Market closed. Live session starts at the next open.",
            "saved": snapshot_header(latest[0]) if latest else None,
        }
    items = _unified_feed(db, "session", 100, market, "", "all", "", only_open=True)
    return {
        "market": market,
        "open": True,
        "items": [item.model_dump(mode="json") for item in items],
        "saved": None,
    }


@router.get("/live-sessions")
def live_sessions(
    market: str = Query("ALL"),
    limit: int = Query(30, ge=1, le=100),
    db: Session = Depends(get_db),
):
    market = market.upper()
    if market not in ("ALL", "INDIA", "US"):
        raise HTTPException(400, "market must be ALL, INDIA or US")
    return [snapshot_header(row) for row in list_snapshots(db, market, limit)]


@router.get("/live-sessions/{snapshot_id}")
def live_session_detail(snapshot_id: int, db: Session = Depends(get_db)):
    row = get_snapshot(db, snapshot_id)
    if not row:
        raise HTTPException(404, "Saved live session not found")
    ids = [int(value) for value in (row.item_ids or [])]
    rows = (
        list(db.execute(select(NewsItem).where(NewsItem.id.in_(ids))).scalars().all())
        if ids else []
    )
    by_id = {item.id: item for item in rows}
    seen = _seen_news_ids(db)
    items = [
        _feed_from_news(by_id[item_id], db, seen=item_id in seen)
        for item_id in ids if item_id in by_id
    ]
    return {
        **snapshot_header(row),
        "items": [item.model_dump(mode="json") for item in items],
    }


@router.get("/reports/{report_id}", response_model=BrokerageReportOut)
def report_detail(report_id: int, db: Session = Depends(get_db)):
    report = db.get(BrokerageReport, report_id)
    if not report:
        raise HTTPException(404, "Brokerage report not found")
    return _report_out(report)


@router.get("/reports/{report_id}/agent-summary")
def report_agent_summary_cached(report_id: int, db: Session = Depends(get_db)):
    """Return the stored agent brief for a report, or ``available: false``."""
    if not db.get(BrokerageReport, report_id):
        raise HTTPException(404, "Brokerage report not found")
    try:
        return get_cached_brokerage_summary(report_id)
    except BrokerageAgentError as exc:
        raise HTTPException(503, str(exc)) from exc


@router.post("/reports/{report_id}/agent-summary")
async def report_agent_summary(
    report_id: int,
    force: bool = Query(False),
    db: Session = Depends(get_db),
):
    """Run the deep agent over one report and store a plain-English brief."""
    if not db.get(BrokerageReport, report_id):
        raise HTTPException(404, "Brokerage report not found")
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(run_brokerage_agent_report, report_id, force),
            timeout=240,
        )
    except asyncio.TimeoutError as exc:
        raise HTTPException(504, "The brokerage agent took too long. Try again.") from exc
    except BrokerageAgentError as exc:
        raise HTTPException(503, str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, f"Brokerage agent error: {str(exc)[:240]}") from exc


@router.get("/agent/jobs")
def agent_jobs_list(kind: str = Query(""), limit: int = Query(50, ge=1, le=200)):
    """Recent agent jobs, newest first. Persisted, so restarts do not erase them."""
    return list_agent_jobs(kind or None, limit)


@router.get("/agent/costs")
def agent_costs(days: int = Query(30, ge=1, le=365)):
    """Token usage and estimated spend, grouped by job kind."""
    return agent_cost_summary(days)


@router.get("/maintenance/retention")
def retention_preview(now: str = Query("")):
    """What the seven-day cleanup would delete, without deleting anything."""
    moment = None
    if now:
        try:
            moment = datetime.fromisoformat(now.replace("Z", "+00:00"))
        except ValueError as exc:
            raise HTTPException(400, "now must be an ISO-8601 timestamp") from exc
    try:
        return retention_status(moment)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/maintenance/retention")
def retention_run(now: str = Query("")):
    """Run the cleanup now. Also runs at 00:05 in each market's local time."""
    moment = None
    if now:
        try:
            moment = datetime.fromisoformat(now.replace("Z", "+00:00"))
        except ValueError as exc:
            raise HTTPException(400, "now must be an ISO-8601 timestamp") from exc
    try:
        return run_retention(moment)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/reports/{report_id}/content")
async def report_content(report_id: int, db: Session = Depends(get_db)):
    """Best-effort readable text from a report's public source page.

    The response always includes the report's own metadata. When the page cannot
    be read, ``error`` explains why and the caller can fall back to the summary.
    """
    report = db.get(BrokerageReport, report_id)
    if not report:
        raise HTTPException(404, "Brokerage report not found")
    out = _report_out(report)
    body = await fetch_report_text(report.url)
    return {
        "report_id": report.id,
        "title": report.title,
        "url": report.url,
        "broker": out.broker,
        "market": out.market,
        "published_at": report.published_at,
        "priority": out.priority,
        "summary": report.summary,
        **body,
    }


@router.get("/news", response_model=list[NewsOut])
def news_feed(
    range: str = Query("today"),
    limit: int = Query(30, ge=1, le=100),
    market: str = Query("ALL"),
    q: str = Query(""),
    event_type: str = Query("all"),
    keywords: str = Query(""),
    db: Session = Depends(get_db),
):
    cutoff = _range_cutoff(range, market)
    terms = _parse_keywords(keywords)
    effective = func.coalesce(NewsItem.published_at, NewsItem.fetched_at)
    stmt = select(NewsItem).where(effective >= cutoff, NewsItem.is_demo.is_(False))
    stmt = stmt.order_by(effective.desc()).limit(limit * 6)
    items = db.execute(stmt).scalars().all()
    if market.upper() != "ALL":
        items = [i for i in items if i.market == market.upper()]
    mapped = [(item, _news_out(item, db)) for item in items]
    # News about a known stock first, then newest first.
    mapped.sort(
        key=lambda pair: (
            bool(pair[1].tickers),
            max((impact_rank(t.impact) for t in pair[1].tickers), default=0),
            pair[0].published_at or pair[0].fetched_at or datetime.min,
        ),
        reverse=True,
    )
    filtered = []
    for _, out in mapped[:limit * 3]:
        if q.strip() or event_type != "all" or terms:
            feed_item = FeedItemOut(
                id=out.id, title=out.title, url=out.url, source_name=out.source_name,
                published_at=out.published_at, market=out.market, brief=out.brief,
                is_demo=out.is_demo, tickers=out.tickers,
                impact=_impact(out.tickers),
            )
            if not _matches(feed_item, q, event_type, terms):
                continue
        filtered.append(out)
        if len(filtered) >= limit:
            break
    return filtered


@router.get("/history/viewed", response_model=list[ViewedNewsOut])
def viewed_history(
    market: str = Query(""),
    limit: int = Query(100, ge=1, le=300),
    db: Session = Depends(get_db),
):
    """Stories the user has opened, newest view first. Shown in History."""
    stmt = (
        select(NewsView, NewsItem)
        .join(NewsItem, NewsView.news_item_id == NewsItem.id)
        .where(NewsItem.is_demo.is_(False))
        .order_by(NewsView.viewed_at.desc())
        .limit(limit * 4)
    )
    rows = db.execute(stmt).all()
    out: list[ViewedNewsOut] = []
    for view, item in rows:
        if market and market.upper() != "ALL" and item.market != market.upper():
            continue
        feed = _feed_from_news(item, db)
        out.append(ViewedNewsOut(
            **feed.model_dump(),
            viewed_at=view.viewed_at,
            view_count=int(view.view_count or 1),
        ))
        if len(out) >= limit:
            break
    return out


@router.post("/news/{item_id}/view")
def mark_viewed(item_id: int, db: Session = Depends(get_db)):
    """Remember that the user opened this story. It then appears in History."""
    item = db.get(NewsItem, item_id)
    if not item:
        raise HTTPException(404, "News item not found")
    view = db.execute(
        select(NewsView).where(NewsView.news_item_id == item_id)
    ).scalars().first()
    if view:
        view.viewed_at = datetime.utcnow()
        view.view_count = int(view.view_count or 0) + 1
    else:
        db.add(NewsView(news_item_id=item_id))
    db.commit()
    feed_cache.bump("story opened")
    return {"ok": True, "news_id": item_id}


def _story(item_id: int) -> NewsStoryOut | None:
    db = SessionLocal()
    try:
        item = db.get(NewsItem, item_id)
        if not item:
            return None
        news = _news_out(item, db)
        stocks = [t.model_dump() for t in news.tickers]
        status = item.article_status or ""
        if item.article_checked_at is None and (is_filing(item) or article_search_available()):
            # First open: read the publisher's article in the background; the
            # summary is rewritten from the full text once it arrives.
            threading.Thread(target=read_article_now, args=(item.id,), daemon=True).start()
            status = "reading"
        summary, points, source = summarise_full(db, item, stocks)
        return NewsStoryOut(
            news=news, summary=summary, key_points=points, summary_source=source, stocks=news.tickers,
            ai_pending=item.ai_checked_at is None,
            article_url=item.article_url or "", article_status=status,
        )
    finally:
        db.close()


@router.post("/forecast/{news_id}")
async def price_forecast(news_id: int, symbol: str = Query(..., max_length=24),
                         exchange: str = Query("NSE", max_length=20)):
    """The prediction agent's forecast for one stock in one story (made once, then stored)."""
    symbol, exchange = _clean_symbol(symbol, exchange)
    result = await asyncio.to_thread(prediction.forecast, news_id, symbol, exchange)
    if result["status"] == "missing":
        raise HTTPException(404, result["note"])
    return result


@router.get("/news/{item_id}/story", response_model=NewsStoryOut)
async def news_story(item_id: int):
    """Article view: source, the AI summary with key points, and the stocks involved."""
    story = await asyncio.to_thread(_story, item_id)
    if story is None:
        raise HTTPException(404, "News item not found")
    return story


_SYMBOL_RE = re.compile(r"^[A-Z0-9.&^=-]{1,24}$")


def _clean_symbol(symbol: str, exchange: str) -> tuple[str, str]:
    symbol = symbol.strip().upper()
    exchange = exchange.strip()
    if not _SYMBOL_RE.match(symbol):
        raise HTTPException(400, "That does not look like a stock symbol.")
    return symbol, exchange


@router.get("/stocks/history", response_model=PriceHistoryOut)
async def stock_history(symbol: str, exchange: str = "", period: str = "1y"):
    """Closing prices for the Analysis tab chart (Angel One)."""
    symbol, exchange = _clean_symbol(symbol, exchange)
    if period not in PERIODS:
        raise HTTPException(400, f"period must be one of {', '.join(PERIODS)}")
    return await asyncio.to_thread(price_history, symbol, exchange, period)


@router.get("/stocks/opening-range", response_model=OpeningRangeOut)
async def stock_opening_range(symbol: str, exchange: str = ""):
    """First-15-minute high/low and past-session statistics (Angel One 5-minute bars)."""
    symbol, exchange = _clean_symbol(symbol, exchange)
    return await asyncio.to_thread(opening_range, symbol, exchange)


@router.post("/stocks/outlook", response_model=StockOutlookOut)
async def stock_outlook_for(body: StockAnalysisIn):
    """AI outlook for any searched stock: fresh news search, cited sources, price levels."""
    symbol, exchange = _clean_symbol(body.symbol, body.exchange)
    market = body.market.upper()
    company = {
        "name": body.name.strip(), "symbol": symbol, "exchange": exchange,
        "market": market if market in ("INDIA", "US") else ("INDIA" if exchange in ("NSE", "BSE") else "US"),
        "aliases": [body.query.strip()] if len(body.query.strip()) >= 3 else [],
        "verified": True,
    }
    return await company_outlook(company, company["market"], refresh=body.refresh)


@router.get("/news/{item_id}/summary", response_model=NewsSummaryOut)
def news_summary(item_id: int, db: Session = Depends(get_db)):
    """The story's AI summary (overview + key points) and the stock behind it.

    Written once per story by the AI and stored, so later opens are instant.
    Falls back to the stored labels or the article's own words without the AI.
    """
    item = db.get(NewsItem, item_id)
    if not item:
        raise HTTPException(404, "News item not found")

    # The AI summary (overview + key points), the same one the story view shows.
    signals = news_with_signals(db, item)
    stocks = [t.model_dump() for t in _news_out(item, db).tickers]
    text, points, source = summarise_full(db, item, stocks)
    if source == "ai":
        primary = signals[0] if signals else None
        ticker = db.execute(
            select(Ticker).where(Ticker.symbol == primary["symbol"], Ticker.exchange == primary["exchange"])
        ).scalars().first() if primary else None
        return NewsSummaryOut(
            news_id=item.id,
            headline=item.title,
            market=item.market,
            symbol=primary["symbol"] if primary else "",
            exchange=primary["exchange"] if primary else "",
            company_name=(ticker.company_name if ticker else primary["company_name"]) if primary else "",
            event_type=primary["event_type"] if primary else "",
            direction=primary["direction"] if primary else "",
            summary=text,
            key_points=points,
            impact=primary["impact"] if primary else "",
            source="ai",
        )

    if signals:
        primary = signals[0]
        ticker = db.execute(
            select(Ticker).where(
                Ticker.symbol == primary["symbol"],
                Ticker.exchange == primary["exchange"],
            )
        ).scalars().first()
        summary, points = stock_summary(item, ticker, signals)
        return NewsSummaryOut(
            news_id=item.id,
            headline=item.title,
            market=item.market,
            symbol=primary["symbol"],
            exchange=primary["exchange"],
            company_name=ticker.company_name if ticker else primary["company_name"],
            event_type=primary["event_type"],
            direction=primary["direction"],
            summary=summary,
            key_points=points,
            impact=primary["impact"],
            source="ai-labels",
        )

    body = (item.body or "").strip()
    summary = body[:320] if body else item.title
    if len(body) > 320:
        cut = summary.rsplit(". ", 1)[0]
        summary = (cut + ".") if cut and cut != summary else summary.rstrip() + "…"

    # No stored signal yet. Match the seeded ticker master first (instant), then
    # fall back to Yahoo search, the same way the full brief resolves a story.
    equity = None
    subject = headline_subject(item.title)
    known = resolve_tickers(db, item.title, item.market, max_results=1) if not subject else []
    if known:
        first = known[0]
        equity = {
            "symbol": first.symbol,
            "exchange": first.exchange,
            "name": first.company_name,
        }
    if not equity:
        equity = resolve_equity(subject or item.title, item.market)
    if equity:
        return NewsSummaryOut(
            news_id=item.id,
            headline=item.title,
            market=item.market,
            symbol=equity["symbol"],
            exchange=equity["exchange"],
            company_name=equity["name"],
            summary=summary,
            key_points=[
                f"Likely stock: {equity['exchange']}:{equity['symbol']} ({equity['name']}).",
                "AI pending: sentiment and impact appear once the AI has read this story.",
                f"Source: {item.source_name}.",
            ],
            source="pending",
        )

    points = [
        f"Source: {item.source_name}.",
        "No listed stock is linked to this story yet; open the full brief to search for one.",
    ]
    if item.published_at:
        points.append(f"Published: {item.published_at.isoformat(timespec='minutes')}.")
    return NewsSummaryOut(
        news_id=item.id,
        headline=item.title,
        market=item.market,
        summary=summary,
        key_points=points,
        source="source summary",
    )


async def _fetch_focus_news(feeds) -> None:
    """Fetch and store fresh coverage for a chat focus, then let the AI label it."""
    db = SessionLocal()
    try:
        result = await ingest_news(db, feeds)
    finally:
        db.close()
    if result.get("inserted_ids"):
        await asyncio.to_thread(label_pending, result["inserted_ids"], 24)


@router.get("/news/stocks/search")
def news_stock_search(q: str = Query("", max_length=60), limit: int = Query(8, ge=1, le=15),
                      db: Session = Depends(get_db)):
    """Type-ahead for the News stock picker: the ticker table first, Yahoo when nothing matches."""
    found = search_stocks(db, q, limit)
    if not found and len(q.strip()) >= 3:
        found = [
            {"name": e["company_name"], "symbol": e["symbol"], "exchange": e["exchange"], "market": e["market"]}
            for e in search_equities(q, limit)
        ]
    return found


@router.post("/news/stocks")
async def news_stocks(body: StockNewsIn):
    """Fetch fresh news for the chosen stocks only; returns the focus that filters the feed to them."""
    market = body.market.upper() if body.market.upper() in ("ALL", "INDIA", "US") else "ALL"
    try:
        return await stock_news([p.model_dump() for p in body.stocks], market, _fetch_focus_news)
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/news/ask")
async def news_ask(body: AssistantAskIn):
    """Chat with the news assistant: sets the News focus and answers from stories."""
    if not ai_available():
        raise HTTPException(
            503,
            "The news assistant needs an AI key. Add ANTHROPIC_API_KEY (or GEMINI_API_KEY) "
            "to .env.local and restart the backend.",
        )
    market = body.market.upper() if body.market.upper() in ("ALL", "INDIA", "US") else "ALL"
    try:
        return await assistant_ask(
            body.message.strip(), [t.model_dump() for t in body.history],
            parse_focus(body.focus), market, _fetch_focus_news,
        )
    except RuntimeError as exc:
        raise HTTPException(502, str(exc)) from exc


_LEGAL_WORDS = {"ltd", "limited", "the"}


def _company_key(name: str) -> str:
    """'Sirca Paints India Ltd' and 'Sirca Paints India Limited' share one key."""
    words = re.findall(r"[a-z0-9]+", (name or "").casefold().replace("&", " and "))
    return " ".join(w for w in words if w not in _LEGAL_WORDS)


def _story_stocks(item: NewsItem) -> set[str]:
    """Every way to tell which companies a story is about: its stock tags, and
    the company an exchange filing names first (known before the AI reads it)."""
    keys: set[str] = set()
    for signal in item.signals:
        keys.add(f"id:{signal.ticker_id}")
        keys.add(_company_key(signal.ticker.company_name))
    if (item.source_key or "").startswith(("nse_", "bse_")) and ":" in item.title:
        keys.add(_company_key(item.title.split(":", 1)[0]))
    keys.discard("")
    return keys


def _focus_headlines(rows: list[NewsItem], count: int = 3) -> list[NewsItem]:
    """The newest stories, at most one per company and never the same title twice."""
    picked: list[NewsItem] = []
    stocks: set[str] = set()
    titles: set[str] = set()
    for item in rows:
        keys, title = _story_stocks(item), _title_key(item.title)
        if keys & stocks or (title and title in titles):
            continue
        picked.append(item)
        stocks |= keys
        titles.add(title)
        if len(picked) == count:
            break
    return picked


@router.get("/summary", response_model=SummaryOut)
def summary(db: Session = Depends(get_db)):
    now = datetime.utcnow()
    # "Today" spans the earliest exchange midnight in scope (IST or ET), not UTC.
    today = _range_cutoff("today", "ALL")
    effective = func.coalesce(NewsItem.published_at, NewsItem.fetched_at)
    news_today = db.execute(select(func.count()).select_from(NewsItem).where(effective >= today)).scalar() or 0
    news_7d = db.execute(
        select(func.count()).select_from(NewsItem).where(effective >= now - timedelta(days=7))
    ).scalar() or 0
    headlines = _focus_headlines(db.execute(
        select(NewsItem).where(NewsItem.is_demo.is_(False)).order_by(effective.desc()).limit(200)
    ).scalars().all())
    # Brokerage numbers come from the Reports pipeline (calls read from reports).
    calls = recent_calls(db, days=7)
    changes = rating_changes(db, days=7)
    # Rating changes first (what moved today), then the latest other calls.
    changed_ids = [r["call_id"] for r in changes["new_buys"] + changes["downgrades_to_sell"]]
    by_id = {c.id: c for c in calls}
    ordered = [by_id[i] for i in changed_ids if i in by_id] + [c for c in calls if c.id not in set(changed_ids)]
    return SummaryOut(
        news_today=int(news_today), news_7d=int(news_7d),
        news_items=int(db.execute(select(func.count()).select_from(NewsItem)).scalar() or 0),
        new_buys=len(changes["new_buys"]),
        downgrades=len(changes["downgrades_to_sell"]),
        top_headlines=[HeadlineOut(
            id=h.id, title=h.title, source_name=h.source_name,
            published_at=h.published_at or h.fetched_at,
        ) for h in headlines],
        top_calls=[CallOut(
            id=c.id, broker=c.report.broker or "Broker", ticker_symbol=c.symbol,
            new_rating=rating_label(c), action=describe(c) or target_move(c) or "call",
        ) for c in ordered[:4]],
    )


def _morning_payload(run: MorningRun, market: str = "") -> dict:
    """market: show only that market's items from an ALL run (the daily build is ALL)."""
    created = run.created_at
    if created and created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    items = sorted(run.items, key=lambda row: abs(row.score or 0.0), reverse=True)
    if market and market != run.market:
        items = [item for item in items if item.market == market]
    return {
        "available": True,
        "id": run.id,
        "run_date": run.run_date,
        "market": market or run.market,
        "created_at": created.isoformat() if created else None,
        "method": run.method,
        "note": run.note,
        "items": [
            {
                "id": item.id,
                "symbol": item.symbol,
                "exchange": item.exchange,
                "company_name": item.company_name,
                "market": item.market,
                "direction": item.direction,
                "probability": item.probability,
                "score": item.score,
                "impact": item.impact or "",
                "brokerage_count": item.brokerage_count,
                "news_count": item.news_count,
                "reasons": item.reasons or [],
            }
            for item in items
        ],
    }


@router.get("/morning")
def morning_list(
    date: str = Query(""),
    market: str = Query("ALL"),
    db: Session = Depends(get_db),
):
    """Today's (or a chosen date's) brokerage-covered movers, with reasons."""
    from .morning import build_morning_list  # noqa: F401 - keeps import cycle-free

    market = market.upper()
    if market not in ("ALL", "INDIA", "US"):
        raise HTTPException(400, "market must be ALL, INDIA or US")
    target = date.strip() or datetime.now(IST).date().isoformat()
    run = db.execute(
        select(MorningRun).where(
            MorningRun.run_date == target, MorningRun.market == market
        )
    ).scalars().first()
    if run:
        return _morning_payload(run)
    if market != "ALL":
        # The daily pipeline builds one ALL list; show this market's part of it.
        run = db.execute(
            select(MorningRun).where(MorningRun.run_date == target, MorningRun.market == "ALL")
        ).scalars().first()
        if run:
            return _morning_payload(run, market)
    return {"available": False, "run_date": target, "market": market, "items": []}


@router.post("/morning/build")
def morning_build(
    market: str = Query("ALL"),
    db: Session = Depends(get_db),
):
    from .morning import build_morning_list

    market = market.upper()
    if market not in ("ALL", "INDIA", "US"):
        raise HTTPException(400, "market must be ALL, INDIA or US")
    result = build_morning_list(db, market)
    run = db.get(MorningRun, result["run_id"]) if result.get("run_id") else None
    if run is None:
        # No list was stored (AI unavailable or it could not answer): say why.
        raise HTTPException(503, result.get("note") or "The morning list could not be built.")
    return _morning_payload(run)


@router.get("/morning/history")
def morning_history(
    limit: int = Query(14, ge=1, le=60),
    market: str = Query("ALL"),
    db: Session = Depends(get_db),
):
    market = market.upper()
    rows = db.execute(
        select(MorningRun)
        .where(MorningRun.market == market)
        .order_by(MorningRun.run_date.desc())
        .limit(limit)
    ).scalars().all()
    return [
        {
            "id": run.id,
            "run_date": run.run_date,
            "market": run.market,
            "created_at": (
                run.created_at.replace(tzinfo=timezone.utc).isoformat()
                if run.created_at and run.created_at.tzinfo is None
                else (run.created_at.isoformat() if run.created_at else None)
            ),
            "items": len(run.items),
            "note": run.note,
        }
        for run in rows
    ]


@router.get("/status", response_model=StatusOut)
def status(db: Session = Depends(get_db)):
    def count(model) -> int:
        return int(db.execute(select(func.count()).select_from(model)).scalar() or 0)

    last = db.execute(select(PipelineRun).order_by(PipelineRun.started_at.desc())).scalars().first()
    latest_kind = db.execute(
        select(Ranking.source_kind).order_by(Ranking.run_at.desc())
    ).scalars().first()
    session = market_context()
    return StatusOut(
        news_items=count(NewsItem),
        news_signals=count(NewsSignal),
        rankings=count(Ranking),
        brokerage_reports=count(BrokerageReport),
        brokerage_actions=count(BrokerageAction),
        last_run_at=last.started_at if last else None,
        last_run_status=last.status if last else None,
        llm_enabled=ai_available(),
        llm_model=ai_model_label(),
        latest_ranking_kind=latest_kind,
        india_market_open=bool(session["india"]["open"]),
        india_market_label=session["india"]["label"],
        us_market_open=bool(session["us"]["open"]),
        us_market_label=session["us"]["label"],
    )


def _evidence_for(ranking: Ranking, db: Session) -> list[EvidenceOut]:
    out: list[EvidenceOut] = []
    for item_id in ranking.evidence_ids or []:
        item = db.get(NewsItem, item_id)
        if not item:
            continue
        signal = db.execute(
            select(NewsSignal).where(
                NewsSignal.news_item_id == item_id,
                NewsSignal.ticker_id == ranking.ticker_id,
            )
        ).scalars().first()
        out.append(EvidenceOut(
            id=item.id, title=item.title, url=item.url, source_name=item.source_name,
            published_at=item.published_at,
            event_type=signal.event_type if signal else None,
            signal_reasoning=signal.reasoning if signal else None,
            is_demo=item.is_demo,
        ))
    return out


def _mover_out(ranking: Ranking, db: Session) -> MoverOut:
    return MoverOut(
        rank=ranking.rank,
        ticker=TickerOut.model_validate(ranking.ticker),
        direction=ranking.direction,
        confidence=ranking.confidence,
        reasoning=ranking.reasoning,
        signal=signal_for(ranking.reasoning, ranking.signal),
        score=ranking.score,
        impact=ranking.impact or "",
        signal_count=ranking.signal_count,
        source_count=ranking.source_count,
        source_kind=ranking.source_kind,
        run_at=ranking.run_at,
        evidence=_evidence_for(ranking, db),
    )


@router.get("/movers", response_model=list[MoverOut])
def movers(
    market: str = Query("ALL"),
    limit: int = Query(15, ge=1, le=50),
    db: Session = Depends(get_db),
):
    latest = db.execute(select(func.max(Ranking.run_at))).scalar()
    if not latest:
        return []
    q = (
        select(Ranking)
        .where(Ranking.run_at == latest)
        .options(joinedload(Ranking.ticker))
        .order_by(Ranking.rank)
    )
    rows = list(db.execute(q).scalars().unique().all())
    if market.upper() != "ALL":
        rows = [r for r in rows if r.ticker.market == market.upper()]
    return [_mover_out(r, db) for r in rows[:limit]]


@router.get("/movers/{ticker_id}", response_model=MoverOut)
def mover_detail(ticker_id: int, db: Session = Depends(get_db)):
    latest = db.execute(select(func.max(Ranking.run_at))).scalar()
    if not latest:
        raise HTTPException(404, "No ranking has been generated yet")
    ranking = db.execute(
        select(Ranking).where(Ranking.run_at == latest, Ranking.ticker_id == ticker_id)
        .options(joinedload(Ranking.ticker))
    ).scalars().first()
    if not ranking:
        raise HTTPException(404, "Ticker not in latest ranking")
    return _mover_out(ranking, db)


def _watchlist_out(item: WatchlistItem) -> WatchlistItemOut:
    return WatchlistItemOut(
        id=item.id,
        symbol=item.symbol,
        ticker=display_ticker(item.symbol, item.exchange),
        exchange=item.exchange,
        company_name=item.company_name,
        market=item.market,
        currency=item.currency,
        created_at=item.created_at,
    )


@router.get("/watchlist", response_model=list[WatchlistItemOut])
def watchlist(db: Session = Depends(get_db)):
    """Companies the user pinned for priority live tracking."""
    rows = db.execute(
        select(WatchlistItem).order_by(WatchlistItem.created_at, WatchlistItem.id)
    ).scalars().all()
    return [_watchlist_out(item) for item in rows]


@router.get("/watchlist/search", response_model=list[WatchlistSearchOut])
def watchlist_search(
    q: str = Query(..., min_length=1),
    limit: int = Query(10, ge=1, le=20),
    db: Session = Depends(get_db),
):
    """Search any listed company or ETF in the world by name or ticker."""
    saved = set(db.execute(select(WatchlistItem.symbol)).scalars().all())
    return [
        WatchlistSearchOut(
            symbol=listing["symbol"],
            ticker=listing["ticker"],
            exchange=listing["exchange"],
            company_name=listing["company_name"],
            market=listing["market"],
            quote_type=listing["quote_type"],
            saved=listing["symbol"] in saved,
        )
        for listing in search_equities(q, limit)
    ]


@router.post("/watchlist", response_model=WatchlistItemOut)
def add_watchlist(payload: WatchlistIn, db: Session = Depends(get_db)):
    """Mark a company as priority. Re-adding refreshes its cached metadata."""
    symbol = payload.symbol.strip().upper()
    if not symbol:
        raise HTTPException(400, "symbol is required")
    if not re.fullmatch(r"[A-Z0-9.&^=_-]{1,30}", symbol):
        raise HTTPException(400, "That is not a valid stock symbol")
    existing = db.execute(
        select(WatchlistItem).where(WatchlistItem.symbol == symbol)
    ).scalars().first()
    if existing:
        if payload.company_name:
            existing.company_name = payload.company_name
        if payload.exchange:
            existing.exchange = payload.exchange.upper()
        if payload.market:
            existing.market = payload.market.upper()
        if payload.currency:
            existing.currency = payload.currency.upper()
        db.commit()
        db.refresh(existing)
        return _watchlist_out(existing)

    exchange = (payload.exchange or "").strip().upper()
    market = (payload.market or "").strip().upper() or market_for(exchange)
    item = WatchlistItem(
        symbol=symbol,
        exchange=exchange,
        company_name=(payload.company_name or symbol).strip(),
        market=market if market in ("INDIA", "US") else "GLOBAL",
        currency=(payload.currency or "").strip().upper(),
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    # Tracked News: look for this stock's coverage now instead of at the next job.
    tracked_news.refresh_in_background([{
        "name": item.company_name, "symbol": item.symbol.split(".")[0] if market == "INDIA" else item.symbol,
        "exchange": exchange, "market": "US" if market == "US" else "INDIA",
    }])
    return _watchlist_out(item)


@router.delete("/watchlist/{item_id}")
def remove_watchlist(item_id: int, db: Session = Depends(get_db)):
    item = db.get(WatchlistItem, item_id)
    if not item:
        raise HTTPException(404, "Watchlist item not found")
    db.delete(item)
    db.commit()
    return {"ok": True, "removed": item_id}


@router.get("/watchlist/quotes", response_model=list[WatchlistQuoteOut])
def watchlist_quotes(db: Session = Depends(get_db)):
    """Live movement for every priority company.

    Prices are refreshed at most every 30 seconds (Angel One for NSE/BSE when
    configured). India and US
    labels follow their own sessions; other world listings are marked global.
    """
    items = list(db.execute(
        select(WatchlistItem).order_by(WatchlistItem.created_at, WatchlistItem.id)
    ).scalars().all())
    if not items:
        return []
    quotes = quotes_for([item.symbol for item in items])
    ctx = market_context()
    out: list[WatchlistQuoteOut] = []
    for item in items:
        quote = quotes.get(item.symbol) or {}
        if item.market == "INDIA":
            market_open: bool | None = bool(ctx["india"]["open"])
            market_label = str(ctx["india"]["label"])
        elif item.market == "US":
            market_open = bool(ctx["us"]["open"])
            market_label = str(ctx["us"]["label"])
        else:
            market_open = None
            market_label = f"{item.exchange or 'Global'} listing"
        base = _watchlist_out(item).model_dump()
        base["currency"] = quote.get("currency") or item.currency
        out.append(WatchlistQuoteOut(
            **base,
            price=quote.get("price"),
            previous_close=quote.get("previous_close"),
            change=quote.get("change"),
            change_percent=quote.get("change_percent"),
            day_high=quote.get("day_high"),
            day_low=quote.get("day_low"),
            volume=quote.get("volume"),
            market_open=market_open,
            market_label=market_label,
            available=bool(quote),
            note="" if quote else (
                "Quote unavailable from Angel One right now." if item.market == "INDIA"
                else "No price: Angel One covers NSE and BSE only."
            ),
            as_of=quote.get("as_of"),
            source=quote.get("source") or "",
        ))
    return out


@router.get("/brokerage/sources", response_model=list[SourceOut])
def brokerage_sources(db: Session = Depends(get_db)):
    rows = db.execute(select(BrokerageSource).order_by(BrokerageSource.name)).scalars().all()
    return [row for row in rows if allowed_broker(row.name.removesuffix(" (priority)"))]


@router.post("/jobs/run")
async def run_all(db: Session = Depends(get_db)):
    return await run_pipeline_async(db)


@router.post("/jobs/{step}")
async def run_step(step: str, db: Session = Depends(get_db)):
    steps = {
        "ingest_news": ingest_news,
        "ingest_brokerage": ingest_brokerage,
        "classify": classify_news_items,
        "rank": build_rankings,
        "brokerage_actions": analyze_brokerage_reports,
    }
    if step not in steps:
        raise HTTPException(404, f"Unknown step: {step}")
    handler = steps[step]
    if step in ("ingest_news", "ingest_brokerage"):
        return await handler(db)
    return handler(db)


@router.post("/reference/seed")
def reference_seed(db: Session = Depends(get_db)):
    return seed_reference_data(db)
