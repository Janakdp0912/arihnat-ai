"""Seven-day news retention (Option A).

The desk keeps the current local trading day plus the six before it — seven
days in total. A story that reaches its eighth day is deleted, together with
everything derived from it:

* its signals (the stock/event interpretations),
* its seen/unseen marker,
* its AI summary,
* dangling id references inside generation, ranking, morning and saved-session
  records.

What is deliberately **kept**:

* saved live-session headers — label, market, opened/closed times and the
  original count, so the archive still shows "24 Nov, INDIA, 30 stories",
* generation headers, per-market batch numbers and counts,
* all brokerage data (it has its own lifecycle).

Each market uses its own local midnight: India at Asia/Kolkata, the US at
America/New_York. The two markets never share a cutoff.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Iterable, Iterator

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .config import settings
from .feed_cache import invalidates
from .market_session import ET, IST

log = logging.getLogger(__name__)

MARKETS = ("INDIA", "US")
_CHUNK = 500


# --------------------------------------------------------------------------- #
# Cutoff
# --------------------------------------------------------------------------- #
def market_cutoff(market: str, now: datetime | None = None) -> datetime:
    """Naive-UTC instant before which a market's news is expired.

    ``retention_days = 7`` keeps today and the previous six local days. On the
    eighth day the story falls before the cutoff and is removed.
    """
    zone = ET if market.upper() == "US" else IST
    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)
    local = reference.astimezone(zone)
    local_start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    cutoff_local = local_start - timedelta(days=max(0, settings.retention_days - 1))
    return cutoff_local.astimezone(timezone.utc).replace(tzinfo=None)


def _chunks(values: list[int], size: int = _CHUNK) -> Iterator[list[int]]:
    for index in range(0, len(values), size):
        yield values[index:index + size]


def _effective_time():
    from .models import NewsItem

    return func.coalesce(NewsItem.published_at, NewsItem.fetched_at)


# --------------------------------------------------------------------------- #
# Purge one market
# --------------------------------------------------------------------------- #
def purge_market(
    db: Session,
    market: str,
    cutoff: datetime,
    *,
    dry_run: bool = False,
) -> dict:
    """Delete one market's expired news and its direct children.

    A cutoff in the future is refused: it would mean "delete everything", which
    is never a legitimate cleanup and has already caused one data loss.
    """
    from .models import NewsAgentSummary, NewsItem, NewsSignal, NewsView

    if cutoff > datetime.utcnow():
        raise ValueError("retention cutoff cannot be in the future")

    market = market.upper()
    stmt = select(NewsItem.id).where(
        NewsItem.market == market,
        NewsItem.is_demo.is_(False),
        _effective_time() < cutoff,
    )
    ids = list(db.execute(stmt.execution_options(all_news=True)).scalars().all())
    counts = {"market": market, "news": len(ids), "signals": 0, "views": 0, "summaries": 0}
    if not ids:
        return counts

    if dry_run:
        for chunk in _chunks(ids):
            counts["signals"] += db.execute(
                select(func.count()).select_from(NewsSignal).where(
                    NewsSignal.news_item_id.in_(chunk)
                )
            ).scalar() or 0
            counts["views"] += db.execute(
                select(func.count()).select_from(NewsView).where(
                    NewsView.news_item_id.in_(chunk)
                )
            ).scalar() or 0
            counts["summaries"] += db.execute(
                select(func.count()).select_from(NewsAgentSummary).where(
                    NewsAgentSummary.news_item_id.in_(chunk)
                )
            ).scalar() or 0
        return counts

    # Children first: explicit deletes work even when the foreign key is not
    # enforced (for example on an older SQLite copy of the database).
    for chunk in _chunks(ids):
        counts["signals"] += db.execute(
            delete(NewsSignal).where(NewsSignal.news_item_id.in_(chunk))
        ).rowcount or 0
        counts["views"] += db.execute(
            delete(NewsView).where(NewsView.news_item_id.in_(chunk))
        ).rowcount or 0
        counts["summaries"] += db.execute(
            delete(NewsAgentSummary).where(NewsAgentSummary.news_item_id.in_(chunk))
        ).rowcount or 0
        db.execute(delete(NewsItem).where(NewsItem.id.in_(chunk)))
    db.commit()
    log.info(
        "Retention: %s removed %s news, %s signals, %s views, %s summaries before %s",
        market, counts["news"], counts["signals"], counts["views"],
        counts["summaries"], cutoff.isoformat(timespec="seconds"),
    )
    return counts


# --------------------------------------------------------------------------- #
# Prune id lists that point at deleted news
# --------------------------------------------------------------------------- #
def _id_list_columns():
    from .models import Generation, LiveSessionSnapshot, MorningItem, Ranking

    return (
        (Generation, "item_ids"),
        (Ranking, "evidence_ids"),
        (MorningItem, "evidence_ids"),
        (LiveSessionSnapshot, "item_ids"),
    )


def prune_references(db: Session) -> dict[str, int]:
    """Remove ids of deleted stories from JSON lists, keeping the parent rows."""
    from .models import NewsItem

    targets = _id_list_columns()
    rows_by_model: dict[type, list] = {}
    referenced: set[int] = set()

    for model, field in targets:
        rows = list(db.execute(select(model)).scalars().all())
        rows_by_model[model] = rows
        for row in rows:
            for value in getattr(row, field) or []:
                try:
                    referenced.add(int(value))
                except (TypeError, ValueError):
                    continue

    if not referenced:
        return {model.__tablename__: 0 for model, _ in targets}

    alive: set[int] = set()
    for chunk in _chunks(sorted(referenced)):
        alive.update(
            int(value) for value in db.execute(
                select(NewsItem.id).where(NewsItem.id.in_(chunk))
                .execution_options(all_news=True)
            ).scalars().all()
        )

    pruned: dict[str, int] = {}
    for model, field in targets:
        changed = 0
        for row in rows_by_model[model]:
            current = [int(value) for value in (getattr(row, field) or [])]
            kept = [value for value in current if value in alive]
            if kept != current:
                setattr(row, field, kept)
                changed += 1
        pruned[model.__tablename__] = changed
    db.commit()
    return pruned


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #
@invalidates
def run_retention(
    now: datetime | None = None,
    *,
    dry_run: bool = False,
) -> dict:
    """Apply the retention window to both markets."""
    from .db import SessionLocal

    if not settings.retention_enabled:
        return {"enabled": False, "dry_run": dry_run}

    cutoffs = {market: market_cutoff(market, now) for market in MARKETS}
    db = SessionLocal()
    try:
        markets = [
            purge_market(db, market, cutoffs[market], dry_run=dry_run)
            for market in MARKETS
        ]
        pruned = {} if dry_run else prune_references(db)
    finally:
        db.close()

    totals = {
        key: sum(item[key] for item in markets)
        for key in ("news", "signals", "views", "summaries")
    }
    result = {
        "enabled": True,
        "dry_run": dry_run,
        "days": settings.retention_days,
        "cutoffs": {
            market: cutoffs[market].isoformat(timespec="seconds") for market in MARKETS
        },
        "totals": totals,
        "markets": markets,
        "pruned": pruned,
    }
    if not dry_run:
        log.info("Retention finished: %s", totals)
    return result


def retention_status(now: datetime | None = None) -> dict:
    """The cutoffs and counts without deleting anything."""
    return run_retention(now, dry_run=True)
