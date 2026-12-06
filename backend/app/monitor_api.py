"""HTTP API for the stock monitor (mounted under /api/monitor)."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import monitor
from .db import get_db
from .models import MonitorAlert, MonitoredStock, NewsItem
from .schemas import StockPick, UTCModel

router = APIRouter(prefix="/monitor", tags=["monitor"])


class MonitoredStockOut(UTCModel):
    id: int
    name: str
    symbol: str
    exchange: str
    market: str
    created_at: datetime


class AlertStockOut(BaseModel):
    id: int
    name: str
    symbol: str
    exchange: str


class AlertOut(UTCModel):
    id: int
    news_id: int
    title: str
    source_name: str
    published_at: Optional[datetime] = None
    created_at: datetime
    read: bool
    stock: AlertStockOut


class MonitorOut(BaseModel):
    stocks: list[MonitoredStockOut]
    alerts: list[AlertOut]
    unread: int


class MarkReadIn(BaseModel):
    ids: Optional[list[int]] = Field(default=None, max_length=200)
    news_id: Optional[int] = None


def _state(db: Session, limit: int) -> MonitorOut:
    stocks = monitor.list_stocks(db)
    rows = db.execute(
        select(MonitorAlert, MonitoredStock, NewsItem)
        .join(MonitoredStock, MonitoredStock.id == MonitorAlert.stock_id)
        .join(NewsItem, NewsItem.id == MonitorAlert.news_item_id)
        .order_by(MonitorAlert.id.desc()).limit(limit)
    ).all()
    return MonitorOut(
        stocks=[MonitoredStockOut.model_validate(s, from_attributes=True) for s in stocks],
        alerts=[
            AlertOut(
                id=a.id, news_id=n.id, title=n.title, source_name=n.source_name or "",
                published_at=n.published_at, created_at=a.created_at, read=a.read,
                stock=AlertStockOut(id=s.id, name=s.name, symbol=s.symbol, exchange=s.exchange),
            )
            for a, s, n in rows
        ],
        unread=monitor.unread_count(db),
    )


@router.get("", response_model=MonitorOut)
def get_monitor(limit: int = Query(40, ge=1, le=100), db: Session = Depends(get_db)):
    """The followed stocks, the latest alerts and the unread count (polled by the page)."""
    return _state(db, limit)


@router.post("/stocks", response_model=MonitorOut)
def follow(body: StockPick, db: Session = Depends(get_db)):
    try:
        monitor.add_stock(db, body.model_dump())
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    monitor.run_in_background()  # look for news right away
    return _state(db, 40)


@router.delete("/stocks/{stock_id}", response_model=MonitorOut)
def unfollow(stock_id: int, db: Session = Depends(get_db)):
    if not monitor.remove_stock(db, stock_id):
        raise HTTPException(404, "That stock is not being followed.")
    return _state(db, 40)


@router.post("/read")
def read(body: MarkReadIn, db: Session = Depends(get_db)):
    """Mark alerts read: by alert ids, by story id, or all of them when neither is given."""
    changed = monitor.mark_read(db, ids=body.ids, news_id=body.news_id) if (body.ids is not None or body.news_id) \
        else monitor.mark_read(db)
    return {"changed": changed, "unread": monitor.unread_count(db)}


@router.post("/run")
def run_now():
    """Check for news about the followed stocks now."""
    monitor.run_in_background()
    return {"started": True}
