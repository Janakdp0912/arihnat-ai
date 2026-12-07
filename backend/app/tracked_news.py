"""Tracked News and Preferred News: the News tab's stock-specific sections.

* **Tracked** shows news about the stocks on the Watchlist.
* **Preferred** shows news about up to ``MAX_PREFERRED`` stocks one browser
  chose. There is no login, so the browser sends a random ``client`` id it keeps
  in local storage and the list is saved on the server under that id.

Both sections are the normal feed filtered by a focus (companies only), so they
share the feed's cache, ordering and live stream. The news poller
(``news_poller``) searches fresh coverage for every followed company, so new
stories land without anyone pressing a button.
"""

from __future__ import annotations

import asyncio
import logging
import re
import threading
import time

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .db import SessionLocal
from .logging_setup import logged
from .models import PreferredStock, WatchlistItem
from .news_assistant import _resolve_picks, focus_feeds, focus_label

log = logging.getLogger(__name__)

MAX_PREFERRED = 25
#: Upper bound on companies searched by one background refresh.
MAX_REFRESH_COMPANIES = 150
LABEL_BATCH = 24
VIEWS = ("generic", "tracked", "preferred")
_CLIENT_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_YAHOO_SUFFIX = {".NS": "NSE", ".BO": "BSE"}

# Resolving a pick can need a network lookup, so each one is remembered.
_RESOLVED_TTL = 6 * 3600
_resolved: dict[tuple, tuple[float, dict]] = {}
_resolved_lock = threading.Lock()


def valid_client(client: str) -> str:
    client = (client or "").strip()
    if not _CLIENT_RE.match(client):
        raise ValueError("Missing or invalid browser id.")
    return client


def stock_key(symbol: str, exchange: str, name: str) -> str:
    return (f"{exchange}:{symbol}" if symbol else name).strip().upper()[:80]


# ----- picks -> focus companies ------------------------------------------- #
def _watchlist_picks(db: Session) -> list[dict]:
    """Watchlist rows hold Yahoo symbols (RELIANCE.NS); news matching needs the exchange symbol."""
    picks = []
    for row in db.execute(select(WatchlistItem).order_by(WatchlistItem.created_at.desc())).scalars():
        symbol, exchange = row.symbol.upper(), (row.exchange or "").upper()
        for suffix, venue in _YAHOO_SUFFIX.items():
            if symbol.endswith(suffix):
                symbol, exchange = symbol[: -len(suffix)], exchange or venue
        market = row.market if row.market in ("INDIA", "US") else ("INDIA" if exchange in ("NSE", "BSE") else "US")
        picks.append({"name": row.company_name or symbol, "symbol": symbol, "exchange": exchange, "market": market})
    return picks


def _preferred_picks(db: Session, client: str) -> list[dict]:
    return [
        {"name": r.name, "symbol": r.symbol, "exchange": r.exchange, "market": r.market}
        for r in list_preferred(db, client)
    ]


def _companies(db: Session, picks: list[dict]) -> list[dict]:
    """Resolve picks to focus companies (names, symbols and aliases), cached."""
    out, seen, now = [], set(), time.monotonic()
    for pick in picks:
        cache_key = (pick.get("name", ""), pick.get("symbol", ""), pick.get("exchange", ""), pick.get("market", ""))
        with _resolved_lock:
            hit = _resolved.get(cache_key)
        if hit and now - hit[0] < _RESOLVED_TTL:
            company = hit[1]
        else:
            found = _resolve_picks(db, [pick], pick.get("market") or "ALL")
            if not found:
                continue
            company = found[0]
            with _resolved_lock:
                _resolved[cache_key] = (now, company)
        key = (company["symbol"] or company["name"]).casefold()
        if key not in seen:
            seen.add(key)
            out.append(company)
    return out


def _focus(companies: list[dict]) -> dict | None:
    if not companies:
        return None
    return {"companies": companies, "topics": [], "publishers": [],
            "label": focus_label(companies, [], [])}


def view_focus(db: Session, view: str, client: str = "") -> tuple[bool, dict | None]:
    """(is_stock_view, focus) for a News section. A stock view with no stocks has no focus."""
    if view == "tracked":
        return True, _focus(_companies(db, _watchlist_picks(db)))
    if view == "preferred":
        try:
            client = valid_client(client)
        except ValueError:
            return True, None
        return True, _focus(_companies(db, _preferred_picks(db, client)))
    return False, None


# ----- preferred list ----------------------------------------------------- #
def list_preferred(db: Session, client: str) -> list[PreferredStock]:
    return list(db.execute(
        select(PreferredStock).where(PreferredStock.client_id == client)
        .order_by(PreferredStock.created_at.desc())
    ).scalars())


@logged()
def add_preferred(db: Session, client: str, pick: dict) -> PreferredStock:
    client = valid_client(client)
    name = str(pick.get("name") or "").strip()[:255]
    symbol = str(pick.get("symbol") or "").strip().upper()[:24]
    exchange = str(pick.get("exchange") or "").strip().upper()[:12]
    if len(name) < 2 and not symbol:
        raise ValueError("Pick a stock to add.")
    key = stock_key(symbol, exchange, name)
    existing = db.execute(
        select(PreferredStock).where(PreferredStock.client_id == client, PreferredStock.key == key)
    ).scalars().first()
    if existing:
        return existing
    count = db.scalar(select(func.count()).select_from(PreferredStock).where(PreferredStock.client_id == client))
    if (count or 0) >= MAX_PREFERRED:
        raise ValueError(f"You can choose up to {MAX_PREFERRED} stocks. Remove one first.")
    market = "US" if str(pick.get("market") or "").upper() == "US" else "INDIA"
    row = PreferredStock(client_id=client, key=key, name=name or symbol, symbol=symbol,
                         exchange=exchange, market=market)
    db.add(row)
    db.commit()
    return row


@logged()
def remove_preferred(db: Session, client: str, stock_id: int) -> bool:
    client = valid_client(client)
    row = db.get(PreferredStock, stock_id)
    if not row or row.client_id != client:
        return False
    db.delete(row)
    db.commit()
    return True


# ----- background refresh ------------------------------------------------- #
def _all_followed_picks(db: Session) -> list[dict]:
    """Watchlist stocks plus every browser's preferred stocks, once each."""
    picks, seen = [], set()
    rows = db.execute(select(PreferredStock).order_by(PreferredStock.created_at.desc())).scalars()
    preferred = [{"name": r.name, "symbol": r.symbol, "exchange": r.exchange, "market": r.market} for r in rows]
    for pick in [*_watchlist_picks(db), *preferred]:
        key = stock_key(pick["symbol"], pick["exchange"], pick["name"])
        if key not in seen:
            seen.add(key)
            picks.append(pick)
    return picks[:MAX_REFRESH_COMPANIES]


async def _ingest(feeds) -> list[int]:
    from .pipeline import ingest_news

    db = SessionLocal()
    try:
        result = await ingest_news(db, feeds)
    finally:
        db.close()
    return list(result.get("inserted_ids") or [])


def refresh_picks(picks: list[dict]) -> dict:
    """Search fresh coverage for these stocks, store it and let the AI label it."""
    db = SessionLocal()
    try:
        focus = _focus(_companies(db, picks))
    finally:
        db.close()
    if not focus:
        return {"stocks": 0, "inserted": 0}
    inserted = asyncio.run(_ingest(focus_feeds(focus, "ALL")))
    if inserted:
        from .pipeline import label_pending

        label_pending(inserted, LABEL_BATCH)
    return {"stocks": len(focus["companies"]), "inserted": len(inserted)}


def refresh_in_background(picks: list[dict]) -> None:
    """Fetch news for newly added stocks right away, off the request."""
    def run():
        try:
            refresh_picks(picks)
        except Exception as exc:  # noqa: BLE001 - a feed outage must not surface as an error
            log.warning("Preferred news: fetching fresh stories failed: %s", exc)

    threading.Thread(target=run, name="preferred-news", daemon=True).start()
