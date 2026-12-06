"""Save a market's live session shortly after it closes, even with no tab open."""

from __future__ import annotations

import logging
from datetime import datetime

from .db import SessionLocal
from .live_session import save_closed_session
from .market_session import CLOSE, ET, IST, US_CLOSE

log = logging.getLogger(__name__)

WINDOW_MINUTES = 45


def _in_close_window(now: datetime, close_at) -> bool:
    if now.weekday() >= 5:
        return False
    minutes = now.hour * 60 + now.minute - (close_at.hour * 60 + close_at.minute)
    return 0 <= minutes <= WINDOW_MINUTES


def save_closed_sessions() -> dict:
    db = SessionLocal()
    saved: list[str] = []
    try:
        for market, zone, close_at in (
            ("INDIA", IST, CLOSE),
            ("US", ET, US_CLOSE),
        ):
            if not _in_close_window(datetime.now(zone), close_at):
                continue
            try:
                row, created = save_closed_session(db, market)
                if created:
                    saved.append(market)
            except Exception as exc:  # noqa: BLE001 - keep the other market going
                log.warning("live-session save failed for %s: %s", market, exc)
                db.rollback()
        return {"saved": saved}
    finally:
        db.close()
