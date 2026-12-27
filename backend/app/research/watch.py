"""Catch brokerage reports soon after they appear, between the two daily runs.

Every ``TICK_MINUTES``:

* a few of the brokerage news searches, in rotation (Google News must not be
  hammered), so each broker is searched every few minutes,
* every ``LISTING_MINUTES``, the brokers' own public report pages,
* only what is new is downloaded and read, so a quiet tick costs no AI calls.

The daily run still does the paid broker-site search and retries failures.
"""

from __future__ import annotations

import asyncio
import logging
import time

from sqlalchemy import func, select

from ..db import SessionLocal
from ..llm import ai_available
from ..logging_setup import logged
from ..pipeline import ingest_brokerage
from ..sources import BROKERAGE_FEEDS, host_paused
from . import runner
from .documents import discover_listings, import_news_calls
from .models import ResearchReport
from .parallel import clear as clear_progress, map_parallel

log = logging.getLogger(__name__)

TICK_MINUTES = 2
FEEDS_PER_TICK = 4
LISTING_MINUTES = 10
MAX_PER_TICK = 8  # reports downloaded or read in one tick; the rest wait a tick

_next_feed = 0
_listed_at = 0.0


def next_feeds() -> list:
    """The next few brokerage searches, going round the list."""
    global _next_feed
    count = min(FEEDS_PER_TICK, len(BROKERAGE_FEEDS))
    picked = [BROKERAGE_FEEDS[(_next_feed + i) % len(BROKERAGE_FEEDS)] for i in range(count)]
    _next_feed = (_next_feed + count) % len(BROKERAGE_FEEDS)
    return [feed for feed in picked if not host_paused(feed.url)]


def _new_ids(db, after: int, status: str) -> list[int]:
    return list(db.execute(
        select(ResearchReport.id).where(ResearchReport.id > after, ResearchReport.status == status)
        .order_by(ResearchReport.id).limit(MAX_PER_TICK)
    ).scalars())


@logged(quiet_when_idle=True)
def watch_job() -> dict:
    global _listed_at
    # Never alongside a full run: both write the same rows.
    if not runner._run_lock.acquire(blocking=False):
        return {"new": 0}
    db = SessionLocal()
    try:
        before = db.scalar(select(func.max(ResearchReport.id))) or 0
        feeds = next_feeds()
        if feeds:
            asyncio.run(ingest_brokerage(db, feeds))
        if time.time() - _listed_at >= LISTING_MINUTES * 60:
            _listed_at = time.time()
            discover_listings(db, MAX_PER_TICK)
        import_news_calls(db)
        new = db.scalar(select(func.count()).select_from(ResearchReport).where(ResearchReport.id > before)) or 0
        if not new:
            return {"new": 0}

        list(map_parallel("Downloading reports", _new_ids(db, before, "discovered"), runner._download_one))
        runner.read_news_articles(db, MAX_PER_TICK)
        if ai_available():
            symbols: set[str] = set()
            for ok, outcome in map_parallel("Reading reports with AI", _new_ids(db, before, "downloaded"), runner._read_one):
                if ok:
                    symbols.update(outcome["symbols"])
            list(map_parallel("Updating companies", sorted(symbols), runner._view_one))
        return {"new": new}
    except Exception:  # noqa: BLE001 - never kill the scheduler
        db.rollback()
        log.exception("Brokerage watch failed")
        return {"error": 1}
    finally:
        db.close()
        clear_progress()
        runner._run_lock.release()
