"""On-demand stock analytics for a news item.

Price history comes from Yahoo Finance via yfinance (no API key). If that
source is unavailable the API returns available=False rather than inventing
numbers.
"""

from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from difflib import SequenceMatcher
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from .logging_setup import logged
from .models import NewsItem, NewsSignal, Ticker
from .probability import impact_of, impact_rank

log = logging.getLogger(__name__)

# Headline/company -> (symbol, exchange, company name). A failed lookup is
# cached as None so one bad story cannot slow every later modal open.
_EQUITY_SEARCH_CACHE: dict[str, Optional[dict]] = {}
_SEARCH_QUOTE_CACHE: dict[str, list] = {}

_COMPANY_STOP_WORDS = {
    "stock", "stocks", "share", "shares", "price", "target", "results", "result",
    "q1", "q2", "q3", "q4", "fy25", "fy26", "fy27", "rises", "rise", "falls", "fall",
    "jumps", "jump", "surges", "surge", "gains", "gain", "drops", "drop", "slides",
    "slips", "soars", "soar", "buy", "sell", "hold", "rating", "upgrade", "downgrade",
    "news", "update", "updates", "outlook", "earnings", "profit", "revenue", "market",
    "markets", "today", "live", "why", "what", "how", "should", "could", "will", "is",
    "are", "on", "in", "after", "before", "as", "wins", "win", "bags", "bagged",
    "announces", "announce", "reports", "report", "buyback", "block", "deal", "stake",
    "watch", "watching", "top", "best", "new", "vs", "amid", "over", "with",
}

_NAME_SUFFIXES = {
    "ltd", "limited", "inc", "incorporated", "corp", "corporation", "company", "co",
    "plc", "holdings", "holding", "group", "technologies", "technology", "industries",
    "enterprises", "the", "and", "of", "&",
}

# Geography words help describe a company ("Whirlpool India") but hurt Yahoo's
# search, so they are tried as a trimmed variant as well.
_GEO_WORDS = {
    "india", "us", "usa", "america", "china", "japan", "europe", "asia",
    "global", "world", "uk", "korea", "taiwan", "canada", "australia",
}


def headline_subject(title: str) -> str:
    """Find the company a Firecrawl headline is primarily about.

    Article markdown often includes market tickers in site navigation.  This
    small title-only extractor avoids linking those unrelated companies.
    """
    target = re.search(
        r"\b(?:upgrades|downgrades)\s+([A-Z][A-Za-z0-9&.'-]*(?:\s+[A-Z][A-Za-z0-9&.'-]*){0,3})",
        title,
    )
    if target:
        return target.group(1).strip(" .'-")
    prefix = re.match(
        r"^[\s‘’“”\"']*([A-Z][A-Za-z0-9&.'-]*(?:\s+[A-Z][A-Za-z0-9&.'-]*){0,3}?)\s+"
        r"(?:shares?|stock|wins?|bags?|secures?|gets?|reports?|posts?|announces?|"
        r"jumps?|surges?|rises?|falls?|drops?|slumps?|snaps?|completes?|appoints?|names?)\b",
        title,
        re.IGNORECASE,
    )
    return prefix.group(1).strip(" .'-") if prefix else ""


def _company_candidates(query: str) -> list[str]:
    """Short, plausible company names at the front of a headline."""
    text = re.split(r"\s+[-–—]\s+", query, maxsplit=1)[0]
    segments = re.split(r"\s*[|:!]\s*|\s*,\s*", text)

    def is_period(lowered: str) -> bool:
        return bool(
            re.fullmatch(r"(?:[qh][1-4])?fy\d{2,4}", lowered)
            or re.fullmatch(r"[qh][1-4]", lowered)
            or re.fullmatch(r"\d+(?:\.\d+)?%?", lowered)
        )

    out: list[str] = []
    for segment in segments[:4]:
        words = re.findall(r"[A-Za-z0-9&.'-]+", segment)
        picked: list[str] = []
        for word in words:
            lowered = word.lower().strip(".'-")
            if is_period(lowered):
                break
            if lowered in _COMPANY_STOP_WORDS:
                if picked:
                    break
                # A headline that opens with a verb or a generic word is not a
                # company-name phrase; skip this segment entirely.
                picked = []
                break
            picked.append(word.strip(".'-"))
            if len(picked) >= 5:
                break
        candidate = " ".join(p for p in picked if p).strip(" .-'&")
        if len(candidate) >= 3 and candidate.lower() not in {c.lower() for c in out}:
            out.append(candidate)
    return out[:2]


def _name_matches(candidate: str, name: str) -> bool:
    """Reject loose Yahoo matches such as 'Modexus' -> 'Modine Manufacturing'."""

    def tokens(value: str) -> list[str]:
        return [
            t for t in re.findall(r"[a-z0-9]+", value.lower())
            if t not in _NAME_SUFFIXES
        ]

    left, right = tokens(candidate), tokens(name)
    if not left or not right:
        return False
    a, b = " ".join(left), " ".join(right)
    # Compare whole name phrases, so "metal" cannot match "critical metals".
    if f" {a} " in f" {b} " or f" {b} " in f" {a} ":
        return True
    if SequenceMatcher(None, a, b).ratio() >= 0.82:
        return True
    common = set(left) & set(right)
    return len(common) >= max(1, min(len(left), len(right)) - 1) and (
        left[0] in right or right[0] in left
    )


def _search_quotes(query: str) -> list:
    key = query.strip().lower()[:120]
    if key in _SEARCH_QUOTE_CACHE:
        return _SEARCH_QUOTE_CACHE[key]
    try:
        import yfinance as yf

        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(yf.Search, query, max_results=8, news_count=0)
            result = future.result(timeout=5)
        quotes = getattr(result, "quotes", []) or []
    except (FutureTimeout, Exception) as exc:
        log.warning("Equity search failed for %r: %s", query[:80], exc)
        quotes = []
    _SEARCH_QUOTE_CACHE[key] = quotes
    return quotes


@logged()
def resolve_equity(query: str, market: str = "") -> Optional[dict]:
    """Find a listed equity for a story that has no curated ticker link.

    We search only short company-name candidates and require the returned
    company name to match, so a generic or unknown headline returns None
    instead of a wrong chart. Listings stay in the story's own market.
    """
    cache_key = f"{(market or '').upper()}|{query.strip().lower()[:180]}"
    if not query.strip():
        return None
    if cache_key in _EQUITY_SEARCH_CACHE:
        return _EQUITY_SEARCH_CACHE[cache_key]

    # Search the name as written, then geography-trimmed and short variants.
    # Yahoo's search often returns nothing for "Whirlpool India" but finds
    # "Whirlpool of India" from the trimmed query.
    expanded: list[str] = []
    for candidate in _company_candidates(query):
        expanded.append(candidate)
        words = candidate.split()
        if len(words) >= 2 and words[0].lower() not in _GEO_WORDS:
            trimmed = [w for w in words if w.lower() not in _GEO_WORDS]
            variant = " ".join(trimmed)
            if trimmed and len(variant) >= 5:
                expanded.append(variant)
            if len(words) >= 3:
                expanded.append(" ".join(words[:2]))

    seen: set[str] = set()
    chosen = None
    for candidate in expanded:
        key = candidate.lower()
        if key in seen:
            continue
        seen.add(key)
        for quote in _search_quotes(candidate):
            if str(quote.get("quoteType", "")).upper() != "EQUITY":
                continue
            symbol = str(quote.get("symbol", "")).strip().upper()
            name = str(quote.get("longname") or quote.get("shortname") or "").strip()
            if not symbol or not name or not _name_matches(candidate, name):
                continue
            suffix = symbol.rsplit(".", 1)[-1] if "." in symbol else ""
            if suffix == "NS":
                exchange = "NSE"
            elif suffix == "BO":
                exchange = "BSE"
            else:
                code = str(quote.get("exchange", "")).upper()
                exchange = "NASDAQ" if code in {"NMS", "NGM", "NCM", "NAS"} else "NYSE" if code in {"NYQ", "NYS"} else code
            if (market or "").upper() == "INDIA" and exchange not in ("NSE", "BSE"):
                continue
            if (market or "").upper() == "US" and exchange in ("NSE", "BSE"):
                continue
            chosen = {
                "symbol": symbol.rsplit(".", 1)[0],
                "exchange": exchange,
                "name": name,
            }
            break
        if chosen:
            break

    _EQUITY_SEARCH_CACHE[cache_key] = chosen
    return chosen


def yahoo_symbol(symbol: str, exchange: str) -> str:
    if exchange == "NSE":
        return f"{symbol}.NS"
    if exchange == "BSE":
        return f"{symbol}.BO"
    return symbol


def _load_prices(symbol: str, exchange: str):
    """(dates, closes, volumes) for the last 3 months, or None."""
    from .price_history import _angel_series
    from .quotes import yahoo_prices_allowed

    ticker = yahoo_symbol(symbol, exchange)
    data = _angel_series(ticker, "3mo", "1d")
    if data and len(data[1]) >= 6:
        return data
    if not yahoo_prices_allowed():
        return None
    try:
        import pandas as pd
        import yfinance as yf
    except ImportError:
        return None
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(
                yf.download, ticker, period="3mo", interval="1d",
                progress=False, auto_adjust=True, threads=False,
            )
            frame = future.result(timeout=18)
    except (FutureTimeout, Exception) as exc:
        log.warning("Price fetch failed for %s: %s", ticker, exc)
        return None
    if frame is None or frame.empty:
        return None
    try:
        if "Close" not in frame.columns:
            return None
        close = frame["Close"]
        volume = frame["Volume"] if "Volume" in frame.columns else None
        if isinstance(close, pd.DataFrame):
            close = close.iloc[:, 0]
        if volume is not None and isinstance(volume, pd.DataFrame):
            volume = volume.iloc[:, 0]
        close = close.dropna()
        if len(close) < 6:
            return None
        dates = [d.strftime("%Y-%m-%d") for d in close.index]
        closes = [round(float(v), 4) for v in close.tolist()]
        volumes = []
        if volume is not None:
            aligned = volume.reindex(close.index).fillna(0)
            volumes = [int(float(v)) for v in aligned.tolist()]
        return dates, closes, volumes
    except Exception as exc:
        log.warning("Price parsing failed for %s: %s", ticker, exc)
        return None


def _rsi(values: list[float], period: int = 14) -> Optional[float]:
    if len(values) <= period:
        return None
    gains, losses = [], []
    for prev, curr in zip(values[-period - 1:-1], values[-period:]):
        change = curr - prev
        gains.append(max(change, 0.0))
        losses.append(max(-change, 0.0))
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(100 - (100 / (1 + rs)), 2)


#: Trading sessions in about 30 calendar days.
MONTH = 21


@logged()
def price_analytics(symbol: str, exchange: str) -> dict:
    result = {
        "available": False,
        "note": "Price data is unavailable right now (Angel One, NSE and BSE only).",
        "symbol": symbol,
        "exchange": exchange,
        "currency": "INR" if exchange in ("NSE", "BSE") else "USD",
        "last_close": None, "change_1d": None, "change_7d": None, "change_30d": None,
        "volatility_30d": None, "rsi14": None, "avg_volume_20d": None,
        "high_30d": None, "low_30d": None, "series": [],
    }
    loaded = _load_prices(symbol, exchange)
    if not loaded:
        return result
    dates, closes, volumes = loaded

    def pct(a: float, b: float) -> float:
        return round((a / b - 1) * 100, 2) if b else 0.0

    returns = [
        (curr / prev - 1) for prev, curr in zip(closes[-MONTH - 1:-1], closes[-MONTH:])
    ] if len(closes) > 2 else []
    volatility = None
    if len(returns) > 2:
        mean = sum(returns) / len(returns)
        variance = sum((r - mean) ** 2 for r in returns) / (len(returns) - 1)
        volatility = round((variance ** 0.5) * (252 ** 0.5) * 100, 2)

    series = []
    for i, (date, close) in enumerate(zip(dates, closes)):
        window = closes[max(0, i - 19):i + 1]
        series.append({
            "date": date,
            "close": close,
            "volume": volumes[i] if i < len(volumes) else 0,
            "ma20": round(sum(window) / len(window), 4) if len(window) >= 5 else None,
        })

    result.update({
        "available": True,
        "note": "Daily closes. Indicator values are computed from this series.",
        "last_close": closes[-1],
        "change_1d": pct(closes[-1], closes[-2]),
        "change_7d": pct(closes[-1], closes[-8]) if len(closes) >= 8 else None,
        # 30 calendar days is about 21 trading sessions. The download holds
        # 3 months, so closes[0] would be a 3-month change.
        "change_30d": pct(closes[-1], closes[-MONTH - 1]) if len(closes) > MONTH else None,
        "volatility_30d": volatility,
        "rsi14": _rsi(closes),
        "avg_volume_20d": int(sum(volumes[-20:]) / len(volumes[-20:])) if volumes else None,
        "high_30d": round(max(closes[-MONTH - 1:]), 4),
        "low_30d": round(min(closes[-MONTH - 1:]), 4),
        "series": series[-60:],
    })
    return result


def stock_summary(item: NewsItem, ticker: Ticker | None, catalysts: list[dict]) -> tuple[str, list[str]]:
    """Present the AI's stored labels for a story as a short summary.

    Used by the per-card Summary action only when the news agent has not
    written its own summary yet. It never calls the model, so it stays instant,
    and it only restates what the AI already decided.
    """
    company = ticker.company_name if ticker else "This stock"
    primary = catalysts[0] if catalysts else {}
    reason = str(primary.get("reasoning") or "").strip()
    event = str(primary.get("event_type") or "news").replace("_", " ")
    sentiment = {"up": "Bullish", "down": "Bearish"}.get(primary.get("direction"), "Neutral")
    impact = impact_of(catalysts) or "unrated"
    summary = reason or f"{company} is in the news ({event})."
    points = [
        f"AI read: {sentiment} · {impact} impact · {event}.",
    ]
    if ticker:
        exchange = getattr(ticker, "exchange", "")
        symbol = getattr(ticker, "symbol", "")
        if symbol:
            points.append(f"Linked stock: {exchange}:{symbol} ({company}).")
    if item.source_name:
        points.append(f"Source: {item.source_name}.")
    return summary, points


def news_with_signals(db: Session, item: NewsItem) -> list[dict]:
    rows = db.execute(
        select(NewsSignal, Ticker)
        .join(Ticker, NewsSignal.ticker_id == Ticker.id)
        .where(NewsSignal.news_item_id == item.id)
    ).all()
    # Every stock the AI linked is shown. (An old rule kept only the company
    # named first in the headline, which hid e.g. Tata Steel in "APL Apollo
    # shares gain on Tata Steel deal".) AI tickers are already checked
    # against the ticker table when they are stored.
    raw = [
        {
            "symbol": ticker.symbol,
            "exchange": ticker.exchange,
            "company_name": ticker.company_name,
            "market": ticker.market,
            "event_type": signal.event_type,
            "direction": signal.direction,
            "materiality": signal.materiality,
            "confidence": signal.confidence,
            "reasoning": signal.reasoning,
            "impact": impact_of([{"materiality": signal.materiality}]),
        }
        for signal, ticker in rows
        if signal.source_kind == "llm"
    ]
    # Strongest AI impact first.
    return sorted(raw, key=lambda r: impact_rank(r["impact"]), reverse=True)
