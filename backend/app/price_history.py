"""Price history and key price levels for the Analysis tab.

Numbers come from Angel One (NSE/BSE). Yahoo Finance fills gaps only when
PRICE_SOURCE=any. Levels (52-week high/low, moving
averages) are computed here, so the AI can refer to them but never has to
make a price up.
"""

from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from threading import Lock

from . import angelone
from .logging_setup import logged
from .quotes import quotes_for, yahoo_prices_allowed
from .analytics import yahoo_symbol

log = logging.getLogger(__name__)

#: period -> (Yahoo period, bar interval, label)
PERIODS = {
    "1d": ("5d", "1m", "1 day"),
    "1m": ("1mo", "1d", "1 month"),
    "6m": ("6mo", "1d", "6 months"),
    "1y": ("1y", "1d", "1 year"),
    "5y": ("5y", "1wk", "5 years"),
    "max": ("max", "1mo", "All available history"),
}
CACHE_SECONDS = 15 * 60
INTRADAY_CACHE_SECONDS = 60
#: Yahoo period -> calendar days asked of Angel One. None: everything it has.
ANGEL_DAYS = {"5d": 7, "1mo": 31, "3mo": 100, "6mo": 183, "1y": 366, "2y": 731, "5y": 1825, "max": None}
_angel_cache: dict[tuple, tuple[float, object]] = {}
#: (ticker, period) -> day of the last one-day move too big to be trading.
_jumps: dict[tuple[str, str], str] = {}
#: Exchange price bands stop most shares at 20% a day, so a 40% step between two
#: closes is almost always a split, bonus or demerger left unadjusted.
JUMP = 0.4

_cache: dict[tuple, tuple[float, object]] = {}
_lock = Lock()


def currency_for(exchange: str) -> str:
    return "INR" if exchange in ("NSE", "BSE") else ("USD" if exchange in (
        "NASDAQ", "NYSE", "AMEX", "NYSE ARCA",
    ) else "")


def _angel_series(ticker: str, period: str, interval: str):
    """(dates, closes, volumes) from Angel One, or None."""
    if period not in ANGEL_DAYS:
        return None
    days = ANGEL_DAYS[period]
    key = (ticker, period, interval)
    ttl = INTRADAY_CACHE_SECONDS if interval == "1m" else CACHE_SECONDS
    with _lock:
        hit = _angel_cache.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
    if days is None:
        rows = angelone.all_daily_candles(ticker)
    else:
        rows = angelone.candles(ticker, "ONE_MINUTE" if interval == "1m" else "ONE_DAY", days)
    if not rows:
        return None
    if interval != "1m":
        jumps = [
            b[0].strftime("%Y-%m-%d") for a, b in zip(rows, rows[1:])
            if a[4] and abs(b[4] / a[4] - 1) >= JUMP
        ]
        _jumps[(ticker, period)] = jumps[-1] if jumps else ""
    if interval == "1m":  # the latest session only
        rows = [r for r in rows if r[0].date() == rows[-1][0].date()]
        points = [(r[0].strftime("%Y-%m-%d %H:%M"), r[4], r[5]) for r in rows]
    elif interval in ("1wk", "1mo"):  # last close of each week/month, volume added up
        weeks: dict = {}
        for r in rows:
            week = r[0].isocalendar()[:2] if interval == "1wk" else (r[0].year, r[0].month)
            weeks[week] = (r[0].strftime("%Y-%m-%d"), r[4], weeks.get(week, ("", 0, 0))[2] + r[5])
        points = list(weeks.values())
    else:
        points = [(r[0].strftime("%Y-%m-%d"), r[4], r[5]) for r in rows]
    if len(points) < 2:
        return None
    data = tuple(list(column) for column in zip(*points))
    with _lock:
        _angel_cache[key] = (time.time(), data)
    return data


def _series(ticker: str, period: str, interval: str):
    """((dates, closes, volumes) or None, source name)."""
    data = _angel_series(ticker, period, interval)
    if data:
        return data, angelone.SOURCE
    # Same basis as Angel One: adjusted for splits and bonuses, not for dividends.
    return _download(ticker, period, interval, dividends=False), "Yahoo Finance"


@logged()
def _download(ticker: str, period: str, interval: str, dividends: bool = True):
    """Dates, closes and volumes from Yahoo, or None. Cached briefly."""
    if not yahoo_prices_allowed():
        return None
    key = (ticker, period, interval, dividends)
    with _lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < CACHE_SECONDS:
            return hit[1]
    try:
        import pandas as pd
        import yfinance as yf
    except ImportError:
        return None
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            frame = pool.submit(
                yf.download, ticker, period=period, interval=interval,
                progress=False, auto_adjust=dividends, threads=False,
            ).result(timeout=20)
    except (FutureTimeout, Exception) as exc:  # noqa: BLE001 - provider may be down
        log.warning("History fetch failed for %s: %s", ticker, exc)
        return None
    if frame is None or frame.empty or "Close" not in frame.columns:
        return None
    close = frame["Close"]
    if isinstance(close, pd.DataFrame):
        close = close.iloc[:, 0]
    close = close.dropna()
    volume = frame["Volume"] if "Volume" in frame.columns else None
    if volume is not None and isinstance(volume, pd.DataFrame):
        volume = volume.iloc[:, 0]
    if len(close) < 2:
        return None
    if interval.endswith("m") and interval != "1mo":  # intraday: latest session only
        close = close[[d.date() == close.index[-1].date() for d in close.index]]
        if len(close) < 2:
            return None
        dates = [d.strftime("%Y-%m-%d %H:%M") for d in close.index]
    else:
        dates = [d.strftime("%Y-%m-%d") for d in close.index]
    closes = [round(float(v), 4) for v in close.tolist()]
    volumes = (
        [int(float(v)) for v in volume.reindex(close.index).fillna(0).tolist()]
        if volume is not None else [0] * len(closes)
    )
    data = (dates, closes, volumes)
    with _lock:
        _cache[key] = (time.time(), data)
    return data


@logged()
def price_history(symbol: str, exchange: str, period: str = "1y") -> dict:
    """Prices over a period; "1d" is the latest session minute by minute."""
    if period not in PERIODS:
        period = "1y"
    yahoo_period, interval, label = PERIODS[period]
    result = {
        "available": False, "symbol": symbol, "exchange": exchange,
        "currency": currency_for(exchange), "period": period, "period_label": label,
        "interval": {"1m": "1-minute", "1d": "daily", "1wk": "weekly", "1mo": "monthly"}[interval],
        "previous_close": None, "source": "", "live": False, "adjusted": True,
        "series": [], "first_close": None, "last_close": None, "change_pct": None,
        "high": None, "low": None, "as_of": None,
        "note": "Price history is unavailable right now.",
    }
    ticker = yahoo_symbol(symbol, exchange)
    data, source = _series(ticker, yahoo_period, interval)
    if not data:
        if not yahoo_prices_allowed():
            result["note"] = (
                "Angel One could not supply prices for this stock right now."
                if angelone.covers(ticker) else
                "No price: Angel One covers NSE and BSE only."
            )
        return result
    dates, closes, volumes = data
    result.update({
        "available": True,
        "series": [
            {"date": d, "close": c, "volume": v} for d, c, v in zip(dates, closes, volumes)
        ],
        "first_close": closes[0],
        "last_close": closes[-1],
        "change_pct": round((closes[-1] / closes[0] - 1) * 100, 2) if closes[0] else None,
        "high": round(max(closes), 4),
        "low": round(min(closes), 4),
        "as_of": dates[-1],
        "source": source,
        "note": f"{result['interval'].capitalize()} closes from {source}"
                + (", adjusted for splits and bonuses, not dividends. Not live prices."
                   if source == "Yahoo Finance" else "."),
    })
    if period in ("5y", "max"):
        result["note"] += " Older prices may not be adjusted for demergers."
    jump = _jumps.get((ticker, yahoo_period))
    if jump and period != "1d":
        result["note"] += (
            f" Caution: the price steps by 40% or more in a day around {jump}, which is usually"
            " an unadjusted split, bonus or demerger, so the change over this period is unreliable."
        )
        result["adjusted"] = False
    if period == "1d":
        _day_view(result, ticker)
    return result


def _day_view(result: dict, ticker: str) -> None:
    """Show times only, and the day's move against the previous close."""
    day = result["as_of"][:10]
    for point in result["series"]:
        point["date"] = point["date"][-5:]
    quote = quotes_for([ticker]).get(ticker) or {}
    price, previous = quote.get("price"), quote.get("previous_close")
    result["as_of"] = day
    if price and previous:
        result.update({
            "last_close": round(price, 2), "previous_close": round(previous, 2),
            "change_pct": round((price / previous - 1) * 100, 2),
            "live": quote.get("source") == angelone.SOURCE,
        })
        result["note"] = f"1-minute chart from {result['source']}; price from {quote.get('source') or result['source']}."


@logged()
def key_levels(symbol: str, exchange: str) -> list[dict]:
    """Real price levels from one year of daily closes, for the AI to refer to."""
    data, _ = _series(yahoo_symbol(symbol, exchange), "1y", "1d")
    if not data:
        return []
    dates, closes, _ = data

    def avg(n: int):
        return round(sum(closes[-n:]) / n, 2) if len(closes) >= n else None

    levels = [
        ("last_close", f"Last close ({dates[-1]})", round(closes[-1], 2)),
        ("high_52w", "52-week high", round(max(closes), 2)),
        ("low_52w", "52-week low", round(min(closes), 2)),
        ("high_1m", "1-month high", round(max(closes[-22:]), 2)),
        ("low_1m", "1-month low", round(min(closes[-22:]), 2)),
        ("ma50", "50-day average", avg(50)),
        ("ma200", "200-day average", avg(200)),
    ]
    return [{"key": k, "label": label, "price": p} for k, label, p in levels if p is not None]
