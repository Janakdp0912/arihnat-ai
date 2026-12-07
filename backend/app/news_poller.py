"""Always-on news poller: catch new stories as soon as they are published.

Runs every ``TICK_SECONDS`` on the server, whether or not anyone has the page
open, and polls each source on its own clock:

* publishers' own RSS feeds (fastest: minutes after publishing) every
  ``DIRECT_OPEN`` seconds while that source's market is open,
* Google News searches, which index stories later and must not be hammered,
  every ``SEARCH_OPEN`` seconds,
* the Watchlist and Preferred stocks' searches on the same clock as Google News,
* everything less often while the market is closed (news still breaks then).

New stories are stored at once (the open page's live stream shows them within
a couple of seconds) and then labelled by the AI. Unchanged feeds answer 304
and a host that says "slow down" (429/503) is rested; see ``sources.fetch_feed``.
"""

from __future__ import annotations

import asyncio
import logging
import random
import threading
import time
from urllib.parse import urlparse

from .db import SessionLocal
from .logging_setup import logged
from .market_session import market_context
from .sources import NEWS_FEEDS, Feed, host_paused

log = logging.getLogger(__name__)

TICK_SECONDS = 30
DIRECT_OPEN, DIRECT_CLOSED = 60, 300
SEARCH_OPEN, SEARCH_CLOSED = 180, 600
LABEL_BATCH = 24
SEARCH_HOSTS = ("news.google.com",)
#: Google News answers 429 when asked too much at once: at most this many
#: searches per tick (the rest stay due and go next tick, most overdue first).
MAX_SEARCHES_PER_TICK = 4

_last_polled: dict[str, float] = {}
_lock = threading.Lock()
_label_lock = threading.Lock()


def is_search(feed: Feed) -> bool:
    host = (urlparse(feed.url).hostname or "").lower()
    return host in SEARCH_HOSTS


def interval_for(feed: Feed, open_markets: set[str]) -> int:
    is_open = feed.market in open_markets
    if is_search(feed):
        return SEARCH_OPEN if is_open else SEARCH_CLOSED
    return DIRECT_OPEN if is_open else DIRECT_CLOSED


def _open_markets() -> set[str]:
    ctx = market_context()
    return {m for m in ("INDIA", "US") if ctx[m.lower()]["open"]}


def _followed_feeds() -> list[Feed]:
    """Searches for every Watchlist and Preferred stock (Tracked / Preferred News)."""
    from .news_assistant import focus_feeds
    from .tracked_news import _all_followed_picks, _companies, _focus

    db = SessionLocal()
    try:
        focus = _focus(_companies(db, _all_followed_picks(db)))
    finally:
        db.close()
    return focus_feeds(focus, "ALL") if focus else []


def due_feeds(feeds: list[Feed], open_markets: set[str], now: float, force: bool = False) -> list[Feed]:
    """Feeds whose interval has passed. A feed never seen before starts at a random
    point in its interval, so the searches spread out instead of firing together.
    ``force`` makes every publisher feed due now; searches still respect the cap."""
    direct, searches = [], []
    for feed in feeds:
        if host_paused(feed.url):
            continue
        interval = interval_for(feed, open_markets)
        last = _last_polled.get(feed.url)
        if last is None:
            last = now - random.uniform(0, interval)
            _last_polled[feed.url] = last
        overdue = now - last - interval
        if is_search(feed):
            if overdue >= 0 or force:
                searches.append((overdue, feed))
        elif force or overdue >= 0:
            direct.append(feed)
    searches.sort(key=lambda pair: pair[0], reverse=True)
    return direct + [feed for _, feed in searches[:MAX_SEARCHES_PER_TICK]]


async def _ingest(feeds: list[Feed]) -> list[int]:
    from .pipeline import ingest_news

    db = SessionLocal()
    try:
        result = await ingest_news(db, feeds)
    finally:
        db.close()
    return list(result.get("inserted_ids") or [])


def poll(market: str = "ALL", force: bool = False) -> dict:
    """Poll the due feeds once (``force``: every feed of ``market`` now)."""
    if not _lock.acquire(blocking=False):
        return {"polled": 0, "inserted": 0, "skipped": 1}
    try:
        open_markets = _open_markets()
        feeds = [f for f in NEWS_FEEDS if f.kind == "news"]
        try:
            feeds += _followed_feeds()
        except Exception as exc:  # noqa: BLE001 - followed stocks must not stop general news
            log.warning("News poller: could not build Watchlist/Preferred searches: %s", exc)
        if market in ("INDIA", "US"):
            feeds = [f for f in feeds if f.market == market]
        now = time.time()
        due = due_feeds(feeds, open_markets, now, force)
        if not due:
            return {"polled": 0, "inserted": 0}
        for feed in due:
            _last_polled[feed.url] = now
        started = time.perf_counter()
        inserted = asyncio.run(_ingest(due))
        took = time.perf_counter() - started
        if inserted:
            log.info("News poller: %d new stories from %d feeds in %.1fs", len(inserted), len(due), took)
            _label_in_background(inserted)
        return {"polled": len(due), "inserted": len(inserted)}
    finally:
        _lock.release()


def _label_in_background(ids: list[int]) -> None:
    """Label off the polling thread, so a slow AI call never delays the next poll.
    Batches run one after another; anything missed is retried by the ai_label job."""
    def run():
        from .pipeline import label_pending

        with _label_lock:
            try:
                label_pending(ids, LABEL_BATCH)
            except Exception as exc:  # noqa: BLE001
                log.warning("News poller: labelling failed (will retry later): %s", exc)

    threading.Thread(target=run, name="poller-label", daemon=True).start()


@logged(quiet_when_idle=True)
def poll_job() -> dict:
    """The scheduled tick (logged only when it stored something)."""
    return {"inserted": poll()["inserted"]}
