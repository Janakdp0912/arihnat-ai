"""Stock monitor: tell the user when news appears about the stocks they follow.

The user adds stocks (any listed company). A job runs every few minutes: it
searches fresh coverage for each stock, lets the AI label what it stored, then
looks at stories that arrived since the stock was added and records one alert
per (stock, story). The browser polls the alerts and shows a pop-up.

An alert is created only for stories that are new to the database *after* the
stock was added and were published in the last two days, so adding a stock does
not flood the screen with old headlines.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .db import SessionLocal
from .logging_setup import logged
from .models import MonitorAlert, MonitoredStock, NewsItem
from .news_assistant import _resolve_picks, filter_items, focus_feeds, parse_focus

log = logging.getLogger(__name__)

MAX_STOCKS = 15
MAX_NEW_PER_STOCK_PER_RUN = 5
FRESH_HOURS = 48
LABEL_BATCH = 24
_run_lock = threading.Lock()


def stock_key(symbol: str, exchange: str, name: str) -> str:
    return (f"{exchange}:{symbol}" if symbol else name).strip().upper()[:80]


def list_stocks(db: Session) -> list[MonitoredStock]:
    return list(db.execute(select(MonitoredStock).order_by(MonitoredStock.created_at.desc())).scalars())


@logged()
def add_stock(db: Session, pick: dict) -> MonitoredStock:
    """Follow a stock. Returns the existing row when it is already followed."""
    name = str(pick.get("name") or "").strip()[:255]
    symbol = str(pick.get("symbol") or "").strip().upper()[:24]
    exchange = str(pick.get("exchange") or "").strip().upper()[:12]
    if len(name) < 2 and not symbol:
        raise ValueError("Pick a stock to follow.")
    key = stock_key(symbol, exchange, name)
    existing = db.execute(select(MonitoredStock).where(MonitoredStock.key == key)).scalars().first()
    if existing:
        return existing
    if db.scalar(select(func.count()).select_from(MonitoredStock)) >= MAX_STOCKS:
        raise ValueError(f"You can follow up to {MAX_STOCKS} stocks. Remove one first.")
    market = "US" if str(pick.get("market") or "").upper() == "US" else "INDIA"
    row = MonitoredStock(key=key, name=name or symbol, symbol=symbol, exchange=exchange, market=market)
    db.add(row)
    db.commit()
    return row


@logged()
def remove_stock(db: Session, stock_id: int) -> bool:
    row = db.get(MonitoredStock, stock_id)
    if not row:
        return False
    db.delete(row)
    db.commit()
    return True


def _focus(db: Session, row: MonitoredStock) -> dict | None:
    pick = {"name": row.name, "symbol": row.symbol, "exchange": row.exchange, "market": row.market}
    companies = _resolve_picks(db, [pick], row.market)
    return parse_focus({"companies": companies, "topics": [], "publishers": []})


@logged(quiet_when_idle=True)
def scan(db: Session) -> dict:
    """Record an alert for each new, recent story about each followed stock."""
    stocks = list_stocks(db)
    if not stocks:
        return {"stocks": 0, "alerts": 0}
    now = datetime.utcnow()
    floor = now - timedelta(hours=FRESH_HOURS)
    earliest = min(s.created_at for s in stocks)
    effective = func.coalesce(NewsItem.published_at, NewsItem.fetched_at)
    rows = list(db.execute(
        select(NewsItem).where(
            NewsItem.fetched_at >= earliest, effective >= floor, NewsItem.is_demo.is_(False),
        ).order_by(NewsItem.fetched_at.desc()).limit(1500)
    ).scalars())
    created = 0
    for stock in stocks:
        focus = _focus(db, stock)
        if not focus:
            continue
        candidates = [r for r in rows if r.fetched_at >= stock.created_at]
        matches = filter_items(db, candidates, focus)
        if not matches:
            continue
        have = set(db.execute(
            select(MonitorAlert.news_item_id).where(MonitorAlert.stock_id == stock.id)
        ).scalars())
        added = 0
        for item in matches:
            if item.id in have or added >= MAX_NEW_PER_STOCK_PER_RUN:
                continue
            db.add(MonitorAlert(stock_id=stock.id, news_item_id=item.id))
            added += 1
        try:
            db.commit()
            created += added
            if added:
                log.info("Monitor: %d new alert(s) for %s", added, stock.name)
        except IntegrityError:  # another run recorded them first
            db.rollback()
    return {"stocks": len(stocks), "alerts": created}


async def _fetch_fresh(db: Session) -> list[int]:
    from .pipeline import ingest_news

    feeds = []
    for stock in list_stocks(db):
        focus = _focus(db, stock)
        if focus:
            feeds.extend(focus_feeds(focus, "ALL"))
    if not feeds:
        return []
    result = await ingest_news(db, feeds)
    return list(result.get("inserted_ids") or [])


@logged(quiet_when_idle=True)
def run_monitor() -> dict:
    """The scheduled job: fetch fresh coverage, label it, record alerts."""
    if not _run_lock.acquire(blocking=False):
        return {"stocks": 0, "alerts": 0, "skipped": 1}
    db = SessionLocal()
    try:
        if not list_stocks(db):
            return {"stocks": 0, "alerts": 0}
        try:
            inserted = asyncio.run(_fetch_fresh(db))
        except Exception as exc:  # noqa: BLE001 - a feed outage must not stop the scan
            log.warning("Monitor: fetching fresh news failed: %s", exc)
            inserted = []
        if inserted:
            from .pipeline import label_pending

            label_pending(inserted, LABEL_BATCH)
        result = scan(db)
        result["fetched_new"] = len(inserted)
        return result
    finally:
        db.close()
        _run_lock.release()


def run_in_background() -> None:
    threading.Thread(target=run_monitor, name="monitor-run", daemon=True).start()


# ----- alerts ------------------------------------------------------------- #
def unread_count(db: Session) -> int:
    return int(db.scalar(select(func.count()).select_from(MonitorAlert).where(MonitorAlert.read.is_(False))) or 0)


def mark_read(db: Session, ids: list[int] | None = None, news_id: int | None = None) -> int:
    stmt = update(MonitorAlert).where(MonitorAlert.read.is_(False))
    if ids is not None:
        stmt = stmt.where(MonitorAlert.id.in_(ids or [-1]))
    if news_id is not None:
        stmt = stmt.where(MonitorAlert.news_item_id == news_id)
    count = db.execute(stmt.values(read=True)).rowcount or 0
    db.commit()
    return int(count)
