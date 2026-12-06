"""Live quotes and global equity search for the priority watchlist.

Yahoo Finance (through yfinance) is the only price source. Every company listed
there can be pinned, including NSE/BSE, US and other world exchanges. Quotes are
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

from .logging_setup import logged

log = logging.getLogger(__name__)

QUOTE_TTL = 30  # seconds a fetched quote stays warm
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

    with _search_lock:
        _search_cache[key] = (now, listings)
    return listings[:limit]


def _fetch_quote(symbol: str) -> Optional[dict]:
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
    }


def quote_for(symbol: str) -> Optional[dict]:
    now = time.time()
    with _quote_lock:
        cached = _quote_cache.get(symbol)
        if cached and now - cached[0] < QUOTE_TTL:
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
            if cached and now - cached[0] < QUOTE_TTL:
                out[symbol] = cached[1]
            elif symbol not in pending:
                pending.append(symbol)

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
