"""Opening range and past-session statistics for the Analysis tab.

Everything here is arithmetic on Yahoo Finance 5-minute bars (Yahoo keeps about
the last 60 days). Nothing is predicted or recommended:

* the **opening range** is the high and low of the first 15 minutes of a session;
* the **past odds** replay one fixed rule over the sessions Yahoo still has and
  count what happened: after a 5-minute bar closed above the opening-range
  high, did the price move up by the size of the range before it dropped back
  to the middle of the range, or the other way round, or neither by the close.

The result describes the past. It says nothing certain about tomorrow.
"""

from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from datetime import datetime, time as dtime, timedelta
from threading import Lock
from zoneinfo import ZoneInfo

from . import angelone
from .analytics import yahoo_symbol
from .quotes import yahoo_prices_allowed
from .logging_setup import logged
from .price_history import currency_for

log = logging.getLogger(__name__)

IST = ZoneInfo("Asia/Kolkata")
ET = ZoneInfo("America/New_York")

#: exchange -> (time zone, open, close, zone label)
SESSIONS = {
    "NSE": (IST, dtime(9, 15), dtime(15, 30), "IST"),
    "BSE": (IST, dtime(9, 15), dtime(15, 30), "IST"),
    "NASDAQ": (ET, dtime(9, 30), dtime(16, 0), "ET"),
    "NYSE": (ET, dtime(9, 30), dtime(16, 0), "ET"),
    "AMEX": (ET, dtime(9, 30), dtime(16, 0), "ET"),
    "NYSE ARCA": (ET, dtime(9, 30), dtime(16, 0), "ET"),
}
RANGE_MINUTES = 15
BAR_MINUTES = 5
MIN_TRIGGERS = 8  # fewer past cases than this say nothing reliable
CACHE_SECONDS = 5 * 60

_cache: dict[str, tuple[float, object]] = {}
_lock = Lock()


# --------------------------------------------------------------------------- #
# Pure calculation (no network): easy to test
# --------------------------------------------------------------------------- #
def _round(value: float) -> float:
    return round(float(value), 2)


def split_sessions(bars: list[tuple], open_at: dtime, close_at: dtime) -> list[dict]:
    """Group ``(datetime, open, high, low, close)`` bars into whole-day sessions.

    A day is kept only when its first bar is the opening bar and the opening
    range (first 15 minutes) is complete. ``partial`` marks a day that has not
    reached the close yet.
    """
    days: dict = {}
    for stamp, o, h, l, c in bars:
        days.setdefault(stamp.date(), []).append((stamp, float(o), float(h), float(l), float(c)))
    sessions = []
    for day in sorted(days):
        rows = sorted(days[day], key=lambda r: r[0])
        first = rows[0][0]
        if (first.hour, first.minute) != (open_at.hour, open_at.minute):
            continue  # missing the opening bar: the range would be wrong
        cutoff = first + timedelta(minutes=RANGE_MINUTES)
        opening = [r for r in rows if r[0] < cutoff]
        if len(opening) < RANGE_MINUTES // BAR_MINUTES:
            continue
        after = [r for r in rows if r[0] >= cutoff]
        last_start = rows[-1][0]
        close_dt = last_start.replace(hour=close_at.hour, minute=close_at.minute)
        sessions.append({
            "date": day,
            "or_high": max(r[2] for r in opening),
            "or_low": min(r[3] for r in opening),
            "after": after,
            "day_high": max(r[2] for r in rows),
            "day_low": min(r[3] for r in rows),
            "last_close": rows[-1][4],
            "partial": last_start < close_dt - timedelta(minutes=BAR_MINUTES * 3),
        })
    return sessions


def replay_breakout(session: dict) -> str | None:
    """What one session did after its first close above the opening-range high.

    Returns ``None`` when no bar closed above the range, otherwise ``target``
    (rose by the range size first), ``stop`` (fell back to the range middle
    first) or ``neither`` (still in between at the close). A bar that touches
    both counts as ``stop``, the less favourable reading.
    """
    high, low = session["or_high"], session["or_low"]
    mid = (high + low) / 2
    entry_at = next((i for i, r in enumerate(session["after"]) if r[4] > high), None)
    if entry_at is None:
        return None
    entry = session["after"][entry_at][4]
    risk = entry - mid
    if risk <= 0:
        return None
    target = entry + risk
    for _, _, bar_high, bar_low, _ in session["after"][entry_at + 1:]:
        if bar_low <= mid:
            return "stop"
        if bar_high >= target:
            return "target"
    return "neither"


def verdict_for(triggered: int, target: int, stop: int) -> str:
    if triggered < MIN_TRIGGERS:
        return "Too few past sessions to say anything reliable."
    resolved = target + stop
    if resolved == 0:
        return "In the past, the move was rarely settled either way before the close."
    share = target / resolved
    if 0.4 <= share <= 0.6:
        return "Close to a coin flip in the past."
    if share > 0.6:
        return "In the past, the price reached the target first more often than it fell back."
    return "In the past, the price fell back first more often than it reached the target."


def compute(bars: list[tuple], open_at: dtime, close_at: dtime, zone_label: str) -> dict:
    """The opening range of the latest session and the past-odds table."""
    sessions = split_sessions(bars, open_at, close_at)
    if not sessions:
        return {}
    latest = sessions[-1]
    high, low = latest["or_high"], latest["or_low"]
    last = latest["last_close"]
    position = "above" if last > high else "below" if last < low else "inside"
    window_end = (datetime.combine(latest["date"], open_at) + timedelta(minutes=RANGE_MINUTES)).time()

    done = [s for s in sessions if not s["partial"]]
    outcomes = [replay_breakout(s) for s in done]
    target = outcomes.count("target")
    stop = outcomes.count("stop")
    neither = outcomes.count("neither")
    triggered = target + stop + neither
    return {
        "latest": {
            "date": latest["date"].isoformat(),
            "window": f"{open_at.strftime('%H:%M')}–{window_end.strftime('%H:%M')} {zone_label}",
            "high": _round(high),
            "low": _round(low),
            "range": _round(high - low),
            "middle": _round((high + low) / 2),
            "day_high": _round(latest["day_high"]),
            "day_low": _round(latest["day_low"]),
            "last_price": _round(last),
            "position": position,
            "partial": latest["partial"],
        },
        "past": {
            "sessions": len(done),
            "triggered": triggered,
            "target_first": target,
            "stop_first": stop,
            "neither": neither,
            "verdict": verdict_for(triggered, target, stop),
        },
    }


# --------------------------------------------------------------------------- #
# Yahoo fetch
# --------------------------------------------------------------------------- #
@logged()
def _download_yahoo_bars(ticker: str, zone: ZoneInfo) -> list[tuple] | None:
    with _lock:
        hit = _cache.get(ticker)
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
                yf.download, ticker, period="60d", interval="5m",
                progress=False, auto_adjust=False, threads=False,
            ).result(timeout=25)
    except (FutureTimeout, Exception) as exc:  # noqa: BLE001 - provider may be down
        log.warning("Intraday fetch failed for %s: %s", ticker, exc)
        return None
    if frame is None or frame.empty:
        return None

    def column(name: str):
        if name not in frame.columns:
            return None
        col = frame[name]
        return col.iloc[:, 0] if isinstance(col, pd.DataFrame) else col

    cols = [column(n) for n in ("Open", "High", "Low", "Close")]
    if any(c is None for c in cols):
        return None
    index = frame.index
    if getattr(index, "tz", None) is None:
        index = index.tz_localize("UTC")
    index = index.tz_convert(zone)
    bars = []
    for i, stamp in enumerate(index):
        o, h, l, c = (float(col.iloc[i]) for col in cols)
        if any(v != v for v in (o, h, l, c)):  # NaN
            continue
        bars.append((stamp.to_pydatetime(), o, h, l, c))
    with _lock:
        _cache[ticker] = (time.time(), bars)
    return bars


def _download_bars(ticker: str, zone: ZoneInfo) -> tuple[list[tuple] | None, str]:
    """(5-minute bars, source): Angel One for NSE/BSE, otherwise Yahoo."""
    key = f"angel:{ticker}"
    with _lock:
        hit = _cache.get(key)
    if hit and time.time() - hit[0] < 60:
        return hit[1], angelone.SOURCE
    rows = angelone.candles(ticker, "FIVE_MINUTE", 60)
    if rows:
        bars = [(r[0], r[1], r[2], r[3], r[4]) for r in rows]
        with _lock:
            _cache[key] = (time.time(), bars)
        return bars, angelone.SOURCE
    if not yahoo_prices_allowed():
        return None, angelone.SOURCE
    return _download_yahoo_bars(ticker, zone), "Yahoo Finance"


@logged()
def opening_range(symbol: str, exchange: str) -> dict:
    """Opening range and past-session odds for one stock, from Yahoo 5-minute bars."""
    out = {
        "available": False, "symbol": symbol, "exchange": exchange,
        "currency": currency_for(exchange), "latest": None, "past": None,
        "rule": (
            "Rule replayed: after a 5-minute bar closes above the opening-range high, did the price "
            "rise by the size of the range before it fell back to the middle of the range?"
        ),
        "note": "Opening range is available for NSE, BSE and US-listed stocks.",
    }
    spec = SESSIONS.get(exchange)
    if not spec:
        return out
    zone, open_at, close_at, label = spec
    bars, source = _download_bars(yahoo_symbol(symbol, exchange), zone)
    if not bars:
        out["note"] = (
            "No intraday prices: Angel One covers NSE and BSE only."
            if exchange not in ("NSE", "BSE") else "Intraday prices are unavailable right now."
        )
        return out
    result = compute(bars, open_at, close_at, label)
    if not result:
        out["note"] = "Not enough recent 5-minute data for this stock."
        return out
    out.update(result)
    out["available"] = True
    out["note"] = (
        f"Calculated from {source} 5-minute bars (about the last 60 days, can lag). "
        "Past statistics only: not a prediction and not investment advice."
    )
    return out
