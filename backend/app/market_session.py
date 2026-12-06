"""Exchange session awareness used by Generate.

The India market (NSE/BSE) trades 09:15-15:30 IST, Monday to Friday. When it is
closed, Generate falls back to the "usual report" plus the top news of the
selected day/timeline. All times are computed with zoneinfo so no external
market-data dependency is required.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
ET = ZoneInfo("America/New_York")

OPEN = time(9, 15)
CLOSE = time(15, 30)
US_OPEN = time(9, 30)
US_CLOSE = time(16, 0)


def _status(
    now: datetime | None,
    zone: ZoneInfo,
    open_at: time,
    close_at: time,
    label: str,
) -> dict:
    current = (now or datetime.now(zone)).astimezone(zone)
    weekday = current.weekday()
    clock = current.time()

    if weekday >= 5:
        return {
            "open": False,
            "session": "weekend",
            "label": f"{label} closed · weekend",
            "reason": "Exchanges are closed on weekends.",
            "local_time": current.strftime("%a %d %b, %H:%M %Z"),
            "next_open": "Monday 09:15 IST" if label == "India" else "Monday 09:30 ET",
        }

    if clock < open_at:
        return {
            "open": False,
            "session": "pre_open",
            "label": f"{label} closed · pre-open",
            "reason": "The trading session has not started yet.",
            "local_time": current.strftime("%a %d %b, %H:%M %Z"),
            "next_open": f"Today {open_at.strftime('%H:%M')} local",
        }

    if clock >= close_at:
        return {
            "open": False,
            "session": "post_close",
            "label": f"{label} closed · after hours",
            "reason": "The trading session has ended for the day.",
            "local_time": current.strftime("%a %d %b, %H:%M %Z"),
            "next_open": f"Next session {open_at.strftime('%H:%M')} local",
        }

    return {
        "open": True,
        "session": "open",
        "label": f"{label} open · live session",
        "reason": "Regular trading hours are in progress.",
        "local_time": current.strftime("%a %d %b, %H:%M %Z"),
        "next_open": f"Closes {close_at.strftime('%H:%M')} local",
    }


def india_market_status(now: datetime | None = None) -> dict:
    return _status(now, IST, OPEN, CLOSE, "India")


def us_market_status(now: datetime | None = None) -> dict:
    return _status(now, ET, US_OPEN, US_CLOSE, "US")


def _session_open(zone: ZoneInfo, open_at: time, now: datetime | None) -> datetime:
    """Most recent session open in the exchange's timezone."""
    current = (now or datetime.now(zone)).astimezone(zone)
    day = current.date()
    if current.weekday() >= 5:
        day -= timedelta(days=current.weekday() - 4)  # back to Friday
    elif current.time() < open_at:
        day -= timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return datetime.combine(day, open_at, tzinfo=zone)


def session_open_utc(market: str, now: datetime | None = None) -> datetime:
    """Start of the current (or most recent) trading session, as naive UTC.

    Used by the "Live session" category: India starts at 09:15 IST, US at
    09:30 ET. For All markets the open session's start is used, or the later
    start when both are open, so the category stays a continuous live window.
    """
    key = (market or "ALL").upper()
    if key == "INDIA":
        opened = _session_open(IST, OPEN, now)
    elif key == "US":
        opened = _session_open(ET, US_OPEN, now)
    else:
        india_open = india_market_status(now)["open"]
        us_open = us_market_status(now)["open"]
        india = _session_open(IST, OPEN, now)
        us = _session_open(ET, US_OPEN, now)
        if india_open and us_open:
            opened = min(india, us)
        elif india_open:
            opened = india
        elif us_open:
            opened = us
        else:
            opened = max(india, us)
    return opened.astimezone(timezone.utc).replace(tzinfo=None)


def market_context(now: datetime | None = None) -> dict:
    """Both sessions plus a short instruction used in the Generate digest."""
    india = india_market_status(now)
    us = us_market_status(now)
    if india["open"]:
        mode = "india_open"
        instruction = (
            "India session is live: lead with India stock news and foreign brokerage calls."
        )
    else:
        mode = "india_closed_fallback"
        instruction = (
            "India session is closed: provide the usual brokerage report plus the top "
            "news of the selected day/timeline, with per-day counts."
        )
    return {
        "india": india,
        "us": us,
        "mode": mode,
        "instruction": instruction,
        "as_of": datetime.now(IST).isoformat(timespec="seconds"),
    }
