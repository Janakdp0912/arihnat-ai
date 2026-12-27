"""Live quotes and global equity search for the priority watchlist.

Yahoo Finance (through yfinance) covers every listing it has, including NSE/BSE,
US and other world exchanges. When Angel One is configured, watchlist-style
quotes for NSE/BSE come from there first, with Yahoo as the fallback. Quotes are
cached for a short window so several open tabs share one upstream call, and a
failed lookup returns None rather than inventing a price.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from datetime import datetime
from typing import Optional

from . import angelone
from .config import settings
from .logging_setup import logged

log = logging.getLogger(__name__)

QUOTE_TTL = 30  # seconds a fetched quote stays warm
LIVE_TTL = 2  # Angel One quotes: the page asks again every few seconds
SEARCH_TTL = 300  # seconds a company search stays cached
QUOTE_TIMEOUT = 10

# Yahoo exchange code -> short display name.
_EXCHANGE_MAP = {
    "NSI": "NSE",
    "BOM": "BSE",
    "NMS": "NASDAQ",
    "NGM": "NASDAQ",
    "NCM": "NASDAQ",
    "NAS": "NASDAQ",
    "NYQ": "NYSE",
    "NYS": "NYSE",
    "ASE": "AMEX",
    "PCX": "NYSE ARCA",
    "JPX": "TSE",
    "GER": "XETRA",
    "FRA": "FRANKFURT",
    "LSE": "LSE",
    "IOB": "LSE",
    "TOR": "TSX",
    "SAO": "B3",
    "SHH": "SSE",
    "SHZ": "SZSE",
    "HKG": "HKEX",
    "ASX": "ASX",
    "NZE": "NZX",
    "JNB": "JSE",
    "KSC": "KRX",
}

_QUOTE_POOL = ThreadPoolExecutor(max_workers=6, thread_name_prefix="watchlist-quote")
_quote_cache: dict[str, tuple[float, Optional[dict]]] = {}
_quote_lock = threading.Lock()
_angel_lock = threading.Lock()
_search_cache: dict[str, tuple[float, list]] = {}
_search_lock = threading.Lock()


def exchange_name(code: str, display: str = "") -> str:
    key = (code or "").upper()
    if key in _EXCHANGE_MAP:
        return _EXCHANGE_MAP[key]
    return (display or key or "GLOBAL").strip()


def market_for(exchange: str) -> str:
    if exchange in ("NSE", "BSE"):
        return "INDIA"
    if exchange in ("NASDAQ", "NYSE", "AMEX", "NYSE ARCA"):
        return "US"
    return "GLOBAL"


def display_ticker(symbol: str, exchange: str) -> str:
    """Strip the Yahoo suffix only where the short ticker is unambiguous."""
    if exchange in ("NSE", "BSE") and "." in symbol:
        return symbol.rsplit(".", 1)[0]
    return symbol


def _number(value) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def normalize_listing(quote: dict) -> Optional[dict]:
    symbol = str(quote.get("symbol") or "").strip().upper()
    if not symbol:
        return None
    exchange = exchange_name(
        str(quote.get("exchange") or ""), str(quote.get("exchDisp") or "")
    )
    return {
        "symbol": symbol,
        "ticker": display_ticker(symbol, exchange),
        "exchange": exchange,
        "company_name": str(
            quote.get("longname") or quote.get("shortname") or symbol
        ).strip(),
        "market": market_for(exchange),
        "quote_type": str(quote.get("quoteType") or "EQUITY").upper(),
    }


@logged()
def search_equities(query: str, limit: int = 10) -> list[dict]:
    """Search any listed equity/ETF worldwide, with a short-lived cache."""
    key = query.strip().lower()[:120]
    if not key:
        return []
    now = time.time()
    with _search_lock:
        cached = _search_cache.get(key)
        if cached and now - cached[0] < SEARCH_TTL:
            return cached[1][:limit]

    quotes: list = []
    try:
        import yfinance as yf

        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(yf.Search, query, max_results=limit + 6, news_count=0)
            result = future.result(timeout=8)
        quotes = getattr(result, "quotes", []) or []
    except (FutureTimeout, Exception) as exc:  # noqa: BLE001 - source may be offline
        log.warning("Watchlist search failed for %r: %s", query[:80], exc)

    listings: list[dict] = []
    seen: set[str] = set()
    for quote in quotes:
        listing = normalize_listing(quote)
        if not listing or listing["symbol"] in seen:
            continue
        if listing["quote_type"] not in ("EQUITY", "ETF"):
            continue
        seen.add(listing["symbol"])
        listings.append(listing)
    listings = indian_first(listings)

    with _search_lock:
        _search_cache[key] = (now, listings)
    return listings[:limit]


def indian_first(listings: list[dict]) -> list[dict]:
    """NSE, then BSE, then the rest. A company listed in India is offered only
    there: prices and news cover NSE and BSE, not its New York or other listing."""
    for listing in listings:
        if listing["symbol"].endswith(".BO"):
            listing.update(exchange="BSE", market="INDIA", ticker=listing["symbol"][:-3])
    rank = {"NSE": 0, "BSE": 1}
    indian = {x["company_name"].casefold() for x in listings if x["exchange"] in rank}
    kept = [x for x in listings
            if x["exchange"] in rank or x["company_name"].casefold() not in indian]
    return sorted(kept, key=lambda x: rank.get(x["exchange"], 2))


def yahoo_prices_allowed() -> bool:
    """Off by default: share prices must come from Angel One."""
    return settings.price_source.strip().lower() == "any"


def _fetch_quote(symbol: str) -> Optional[dict]:
    if not yahoo_prices_allowed():
        return None
    import yfinance as yf

    fast = yf.Ticker(symbol).fast_info
    last = _number(getattr(fast, "last_price", None))
    previous = _number(getattr(fast, "previous_close", None))
    if last is None:
        return None
    change = last - previous if previous not in (None, 0) else None
    percent = (change / previous * 100) if change is not None and previous else None
    return {
        "price": last,
        "previous_close": previous,
        "change": change,
        "change_percent": percent,
        "day_high": _number(getattr(fast, "day_high", None)),
        "day_low": _number(getattr(fast, "day_low", None)),
        "volume": _number(getattr(fast, "last_volume", None)),
        "currency": str(getattr(fast, "currency", "") or ""),
        "as_of": datetime.utcnow(),
        "source": "Yahoo",
    }


def _warm(cached: Optional[tuple], now: float) -> bool:
    if not cached:
        return False
    live = bool(cached[1]) and cached[1].get("source") == angelone.SOURCE
    return now - cached[0] < (LIVE_TTL if live else QUOTE_TTL)


def quote_for(symbol: str) -> Optional[dict]:
    now = time.time()
    with _quote_lock:
        cached = _quote_cache.get(symbol)
        if _warm(cached, now):
            return cached[1]
    try:
        value = _QUOTE_POOL.submit(_fetch_quote, symbol).result(timeout=QUOTE_TIMEOUT)
    except (FutureTimeout, Exception) as exc:  # noqa: BLE001 - source may be offline
        log.warning("Quote failed for %s: %s", symbol, exc)
        value = None
    with _quote_lock:
        _quote_cache[symbol] = (now, value)
    return value


@logged()
def quotes_for(symbols: list[str]) -> dict[str, Optional[dict]]:
    """Fetch several quotes at once, reusing the cache for warm symbols."""
    now = time.time()
    out: dict[str, Optional[dict]] = {}
    pending: list[str] = []
    with _quote_lock:
        for symbol in symbols:
            cached = _quote_cache.get(symbol)
            if _warm(cached, now):
                out[symbol] = cached[1]
            elif symbol not in pending:
                pending.append(symbol)

    # One Angel One request at a time, and whoever waited reuses what it brought
    # back: its rate limit would otherwise queue every open page behind the next.
    if any(angelone.covers(symbol) for symbol in pending):
        with _angel_lock:
            with _quote_lock:
                for symbol in list(pending):
                    cached = _quote_cache.get(symbol)
                    # Anything fetched since this request arrived is new enough,
                    # however long the queue for the lock was.
                    if cached and (cached[0] >= now or _warm(cached, time.time())):
                        out[symbol] = cached[1]
                        pending.remove(symbol)
            for symbol, value in angelone.quotes(pending).items():
                with _quote_lock:
                    _quote_cache[symbol] = (time.time(), value)
                out[symbol] = value
                pending.remove(symbol)

    futures = {_QUOTE_POOL.submit(_fetch_quote, symbol): symbol for symbol in pending}
    deadline = time.time() + QUOTE_TIMEOUT
    for future, symbol in futures.items():
        try:
            value = future.result(timeout=max(0.5, deadline - time.time()))
        except (FutureTimeout, Exception) as exc:  # noqa: BLE001
            log.warning("Quote failed for %s: %s", symbol, exc)
            future.cancel()
            value = None
        with _quote_lock:
            _quote_cache[symbol] = (time.time(), value)
        out[symbol] = value
    return out
