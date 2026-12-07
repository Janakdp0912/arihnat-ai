"""HTTP API for the Preferred News list (mounted under /api/news/preferred).

Every call names the browser with ``client`` (a random id the page keeps in
local storage); a browser only ever sees and changes its own list.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from . import tracked_news
from .db import get_db
from .schemas import StockPick, UTCModel

router = APIRouter(prefix="/news/preferred", tags=["news"])


class PreferredStockOut(UTCModel):
    id: int
    name: str
    symbol: str
    exchange: str
    market: str
    created_at: datetime


class PreferredOut(BaseModel):
    stocks: list[PreferredStockOut]
    max: int = tracked_news.MAX_PREFERRED


class PreferredIn(BaseModel):
    client: str = Field(min_length=8, max_length=64)
    stock: StockPick


def _state(db: Session, client: str) -> PreferredOut:
    rows = tracked_news.list_preferred(db, client)
    return PreferredOut(stocks=[PreferredStockOut.model_validate(r, from_attributes=True) for r in rows])


def _client(client: str) -> str:
    try:
        return tracked_news.valid_client(client)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("", response_model=PreferredOut)
def get_preferred(client: str = Query("", max_length=64), db: Session = Depends(get_db)):
    """This browser's preferred stocks."""
    return _state(db, _client(client))


@router.post("", response_model=PreferredOut)
def add_preferred(body: PreferredIn, db: Session = Depends(get_db)):
    client = _client(body.client)
    pick = body.stock.model_dump()
    try:
        tracked_news.add_preferred(db, client, pick)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    tracked_news.refresh_in_background([pick])  # its news shows up without waiting for the job
    return _state(db, client)


@router.delete("/{stock_id}", response_model=PreferredOut)
def remove_preferred(stock_id: int, client: str = Query("", max_length=64), db: Session = Depends(get_db)):
    client = _client(client)
    if not tracked_news.remove_preferred(db, client, stock_id):
        raise HTTPException(404, "That stock is not in your preferred list.")
    return _state(db, client)
