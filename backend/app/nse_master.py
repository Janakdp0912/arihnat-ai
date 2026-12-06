"""Load NSE's full list of listed equities into the ticker table.

Source: NSE's public equity list (EQUITY_L.csv, about 2,600 companies with
ISIN). The archive host has no robots.txt. Hand-curated tickers (with their
nicknames) are never overwritten; only their ISIN is filled in.
"""

from __future__ import annotations

import csv
import io
import logging
import re

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from .logging_setup import logged
from .models import Ticker
from .research.sources import USER_AGENT

log = logging.getLogger(__name__)

EQUITY_LIST_URLS = (
    "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv",
    "https://archives.nseindia.com/content/equities/EQUITY_L.csv",
)
MIN_ROWS = 1000  # a short file means a broken download; keep the old list


@logged()
def _download() -> list[dict]:
    for url in EQUITY_LIST_URLS:
        try:
            response = httpx.get(url, timeout=40, headers={"User-Agent": USER_AGENT}, follow_redirects=True)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            log.warning("NSE equity list failed from %s: %s", url, type(exc).__name__)
            continue
        reader = csv.DictReader(io.StringIO(response.text))
        rows = [{(k or "").strip(): (v or "").strip() for k, v in row.items()} for row in reader]
        if len(rows) >= MIN_ROWS:
            return rows
        log.warning("NSE equity list from %s had only %s rows", url, len(rows))
    return []


def base_name(name: str) -> str:
    """'Landmark Cars Limited' -> 'Landmark Cars'."""
    cleaned = re.sub(r"\s+(limited|ltd\.?)$", "", name.strip(), flags=re.I)
    return re.sub(r"\s+", " ", cleaned).strip()


@logged()
def load_nse_master(db: Session) -> dict:
    rows = _download()
    if not rows:
        return {"loaded": 0, "error": "NSE equity list unavailable"}
    existing = {
        t.symbol: t for t in db.execute(select(Ticker).where(Ticker.exchange == "NSE")).scalars()
    }
    added = updated = 0
    for row in rows:
        symbol = row.get("SYMBOL", "").upper()
        name = row.get("NAME OF COMPANY", "")
        isin = row.get("ISIN NUMBER", "")
        if not symbol or not name:
            continue
        ticker = existing.get(symbol)
        if ticker:
            if isin and ticker.isin != isin:
                ticker.isin = isin
                updated += 1
            if ticker.origin == "nse_master" and ticker.company_name != name:
                ticker.company_name = name  # renamed company
                updated += 1
            continue
        short = base_name(name)
        db.add(Ticker(
            symbol=symbol, exchange="NSE", company_name=name, market="INDIA",
            aliases=[short] if short != name else [], sector=None,
            origin="nse_master", isin=isin,
        ))
        added += 1
    db.commit()
    log.info("NSE equity list: %s added, %s updated, %s in file", added, updated, len(rows))
    return {"loaded": len(rows), "added": added, "updated": updated}


def refresh_nse_master() -> dict:
    """Scheduler entry point (own session)."""
    from .db import SessionLocal

    db = SessionLocal()
    try:
        return load_nse_master(db)
    except Exception:  # noqa: BLE001 - never break the scheduler
        db.rollback()
        log.exception("NSE equity list refresh failed")
        return {"loaded": 0, "error": "refresh failed"}
    finally:
        db.close()
