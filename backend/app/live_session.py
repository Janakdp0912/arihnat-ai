"""Saved live-session snapshots.

When a market closes, the live feed clears. This module freezes what was in that
session so the user can reopen it later from the Live session window.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import NewsItem
from .market_session import CLOSE, ET, IST, US_CLOSE, session_open_utc
from .models import LiveSessionSnapshot

_LABELS = {"INDIA": "India", "US": "US", "ALL": "All markets"}


def _zone(market: str):
    return ET if (market or "").upper() == "US" else IST


def session_start(market: str) -> datetime:
    """Start of the session being saved, as naive UTC."""
    key = (market or "ALL").upper()
    if key == "ALL":
        # Capture the earlier of the two sessions so neither is cut off.
        return min(session_open_utc("INDIA"), session_open_utc("US"))
    return session_open_utc(key)


def _opened_local(market: str, opened_at: datetime) -> datetime:
    return opened_at.replace(tzinfo=timezone.utc).astimezone(_zone(market))


def session_key(market: str, opened_at: datetime) -> str:
    """Key by the session's own local date, not by when it was saved."""
    key = (market or "ALL").upper()
    return f"{key}:{_opened_local(key, opened_at).date().isoformat()}"


def _scheduled_close(market: str, opened_at: datetime) -> datetime:
    """The exchange close for that session, as naive UTC."""
    key = (market or "ALL").upper()
    local_open = _opened_local(key, opened_at)
    day = local_open.date()

    def close_for(zone, clock):
        return datetime.combine(day, clock, tzinfo=zone).astimezone(timezone.utc).replace(tzinfo=None)

    if key == "INDIA":
        return close_for(IST, CLOSE)
    if key == "US":
        return close_for(ET, US_CLOSE)
    # All markets: the later of the two close times.
    return max(close_for(IST, CLOSE), close_for(ET, US_CLOSE))


def save_snapshot(
    db: Session,
    market: str,
    items,
    opened_at: datetime | None = None,
    closed_at: datetime | None = None,
    force: bool = False,
) -> tuple[LiveSessionSnapshot | None, bool]:
    """Create (or refresh) one snapshot. Returns ``(row, created)``."""
    key = (market or "ALL").upper()
    if key not in _LABELS:
        raise ValueError("market must be ALL, INDIA or US")
    if not items:
        return None, False

    opened = (opened_at or session_start(key)).replace(tzinfo=None)
    identifier = session_key(key, opened)
    local_day = _opened_local(key, opened).date().isoformat()
    now = datetime.utcnow()
    # A session saved while still open is closed at the save time; a later save
    # records the exchange's real close time.
    closed = (closed_at or min(now, _scheduled_close(key, opened))).replace(tzinfo=None)

    existing = db.execute(
        select(LiveSessionSnapshot).where(LiveSessionSnapshot.session_key == identifier)
    ).scalars().first()
    if existing and not force:
        return existing, False

    ids = [int(item if isinstance(item, int) else item.id) for item in items]
    if existing is None:
        existing = LiveSessionSnapshot(
            session_key=identifier,
            market=key,
            label=f"{local_day} · {_LABELS[key]} session",
            opened_at=opened,
            closed_at=closed,
            item_ids=ids,
            count=len(ids),
        )
        db.add(existing)
    else:
        existing.label = f"{local_day} · {_LABELS[key]} session"
        existing.opened_at = opened
        existing.closed_at = closed
        existing.item_ids = ids
        existing.count = len(ids)
    db.commit()
    db.refresh(existing)
    return existing, True


def capture_ids(db: Session, market: str, limit: int = 150) -> list[int]:
    """Ids of stories in the session being saved (no presentation objects needed)."""
    key = (market or "ALL").upper()
    opened = session_start(key)
    effective = func.coalesce(NewsItem.published_at, NewsItem.fetched_at)
    stmt = select(NewsItem.id).where(
        effective >= opened, NewsItem.is_demo.is_(False)
    )
    if key != "ALL":
        stmt = stmt.where(NewsItem.market == key)
    stmt = stmt.order_by(effective.desc()).limit(max(1, min(limit, 200)))
    return [int(value) for value in db.execute(stmt).scalars().all()]


def save_closed_session(db: Session, market: str) -> tuple[LiveSessionSnapshot | None, bool]:
    """Capture and save a market's session without needing a browser tab."""
    ids = capture_ids(db, market)
    if not ids:
        return None, False
    return save_snapshot(db, market, ids, opened_at=session_start(market))


def list_snapshots(db: Session, market: str = "ALL", limit: int = 30):
    stmt = select(LiveSessionSnapshot)
    if (market or "ALL").upper() != "ALL":
        stmt = stmt.where(LiveSessionSnapshot.market == market.upper())
    stmt = stmt.order_by(LiveSessionSnapshot.closed_at.desc()).limit(limit)
    return list(db.execute(stmt).scalars().all())


def get_snapshot(db: Session, snapshot_id: int):
    return db.get(LiveSessionSnapshot, snapshot_id)


def snapshot_header(row: LiveSessionSnapshot) -> dict:
    def aware(value: datetime | None):
        if not value:
            return None
        return (value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value).isoformat()

    return {
        "id": row.id,
        "market": row.market,
        "session_key": row.session_key,
        "label": row.label,
        "opened_at": aware(row.opened_at),
        "closed_at": aware(row.closed_at),
        "count": row.count,
        "created_at": aware(row.created_at),
    }
