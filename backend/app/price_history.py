"""Price history and key price levels for the Analysis tab.

All numbers come from Yahoo Finance closes. Levels (52-week high/low, moving
averages) are computed here, so the AI can refer to them but never has to
make a price up.
"""

from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from threading import Lock

from .logging_setup import logged
from .analytics import yahoo_symbol

log = logging.getLogger(__name__)

#: period -> (Yahoo period, bar interval, label)
PERIODS = {
    "1m": ("1mo", "1d", "1 month"),
    "6m": ("6mo", "1d", "6 months"),
    "1y": ("1y", "1d", "1 year"),
    "5y": ("5y", "1wk", "5 years"),
    "max": ("max", "1mo", "All available history"),
}
CACHE_SECONDS = 15 * 60

_cache: dict[tuple, tuple[float, object]] = {}
_lock = Lock()


def currency_for(exchange: str) -> str:
    return "INR" if exchange in ("NSE", "BSE") else ("USD" if exchange in (
        "NASDAQ", "NYSE", "AMEX", "NYSE ARCA",
    ) else "")


@logged()
def _download(ticker: str, period: str, interval: str):
    """Dates, closes and volumes from Yahoo, or None. Cached briefly."""
    key = (ticker, period, interval)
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
                progress=False, auto_adjust=True, threads=False,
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
    """Closing prices over a period, from Yahoo Finance."""
    if period not in PERIODS:
        period = "1y"
    yahoo_period, interval, label = PERIODS[period]
    result = {
        "available": False, "symbol": symbol, "exchange": exchange,
        "currency": currency_for(exchange), "period": period, "period_label": label,
        "interval": {"1d": "daily", "1wk": "weekly", "1mo": "monthly"}[interval],
        "series": [], "first_close": None, "last_close": None, "change_pct": None,
        "high": None, "low": None, "as_of": None,
        "note": "Price history is unavailable from Yahoo Finance right now.",
    }
    data = _download(yahoo_symbol(symbol, exchange), yahoo_period, interval)
    if not data:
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
        "note": f"{result['interval'].capitalize()} closes from Yahoo Finance, adjusted for "
                "splits and dividends. Not live prices.",
    })
    return result


@logged()
def key_levels(symbol: str, exchange: str) -> list[dict]:
    """Real price levels from one year of daily closes, for the AI to refer to."""
    data = _download(yahoo_symbol(symbol, exchange), "1y", "1d")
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
