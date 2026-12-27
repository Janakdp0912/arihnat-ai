"""Sunday night wipe: clear the week's news, keeping Friday's close onward.

Runs Sunday 23:59 IST. Deleted: stories older than the last Friday 15:30 IST
(with their tags, AI summaries, viewing history and alerts), saved sessions up
to then, the Morning lists and the Movers rankings. Kept: newer stories,
brokerage research, price forecasts and their results, and the user's stocks.

Everything deleted is first written to data/backups/. To bring it back:

    python -m app.weekly_wipe restore data/backups/weekly-YYYY-MM-DD-HHMM.json.gz

Preview without deleting:  python -m app.weekly_wipe preview
"""
from __future__ import annotations

import gzip
import json
import logging
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import DateTime, delete, func, insert, select, true
from sqlalchemy.orm import Session

from .config import settings
from .feed_cache import invalidates
from .market_session import IST
from .models import (LiveSessionSnapshot, MonitorAlert, MorningItem, MorningRun, NewsAgentSummary,
                     NewsItem, NewsSignal, NewsView, Ranking, WipedStory)
from .research.documents import DATA_DIR

log = logging.getLogger(__name__)

#: Next to the research files, so on a server it is on the same volume (/data).
BACKUP_DIR = DATA_DIR.parent / "backups"
BACKUPS_KEPT = 8
#: How long a deleted story is remembered, so the feeds cannot bring it back.
REMEMBER_DAYS = 30
#: Parents before children, so a restore can insert in this order.
TABLES = (NewsItem, NewsSignal, NewsView, NewsAgentSummary, MonitorAlert,
          MorningRun, MorningItem, Ranking, LiveSessionSnapshot)


def friday_close(now: datetime | None = None) -> datetime:
    """The latest Friday 15:30 IST that has passed, as naive UTC."""
    local = (now or datetime.now(timezone.utc)).astimezone(IST)
    close = local.replace(hour=15, minute=30, second=0, microsecond=0)
    close -= timedelta(days=(local.weekday() - 4) % 7)
    if close > local:
        close -= timedelta(days=7)
    return close.astimezone(timezone.utc).replace(tzinfo=None)


def _doomed(cutoff: datetime) -> dict:
    """The WHERE clause for what goes from each table."""
    news = select(NewsItem.id).where(
        NewsItem.is_demo.is_(False),
        func.coalesce(NewsItem.published_at, NewsItem.fetched_at) < cutoff,
    )
    every = true()
    return {
        NewsItem: NewsItem.id.in_(news),
        NewsSignal: NewsSignal.news_item_id.in_(news),
        NewsView: NewsView.news_item_id.in_(news),
        NewsAgentSummary: NewsAgentSummary.news_item_id.in_(news),
        MonitorAlert: MonitorAlert.news_item_id.in_(news),
        MorningRun: every,
        MorningItem: every,
        Ranking: every,  # rebuilt from the stories that remain
        LiveSessionSnapshot: LiveSessionSnapshot.closed_at <= cutoff,
    }


def _rows(db: Session, model, where) -> list[dict]:
    query = select(model.__table__).where(where).execution_options(all_news=True)
    return [dict(row) for row in db.execute(query).mappings()]


def _backup(rows: dict[str, list[dict]], now: datetime, folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"weekly-{now.astimezone(IST):%Y-%m-%d-%H%M}.json.gz"
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        json.dump(rows, handle, default=lambda value: value.isoformat(), ensure_ascii=False)
    for old in sorted(folder.glob("weekly-*.json.gz"))[:-BACKUPS_KEPT]:
        old.unlink()
    return path


@invalidates
def wipe(db: Session, now: datetime | None = None, *, dry_run: bool = False,
         folder: Path = BACKUP_DIR) -> dict:
    now = now or datetime.now(timezone.utc)
    cutoff = friday_close(now)
    doomed = _doomed(cutoff)
    rows = {model.__tablename__: _rows(db, model, doomed[model]) for model in TABLES}
    result = {"cutoff_utc": cutoff.isoformat(), "dry_run": dry_run,
              "deleted": {name: len(found) for name, found in rows.items()}}
    if dry_run or not any(rows.values()):
        return result

    # A backup that cannot be written stops the wipe: nothing is deleted.
    result["backup"] = str(_backup(rows, now, folder))

    remembered = now.astimezone(timezone.utc).replace(tzinfo=None)
    db.execute(delete(WipedStory).where(
        WipedStory.wiped_at < remembered - timedelta(days=REMEMBER_DAYS)))
    known = set(db.execute(select(WipedStory.content_hash)).scalars())
    db.add_all(WipedStory(content_hash=r["content_hash"], wiped_at=remembered)
               for r in rows["news_items"] if r["content_hash"] not in known)
    # Children first. Deleted by id, so the set cannot change under our feet.
    for model in reversed(TABLES):
        ids = [r["id"] for r in rows[model.__tablename__]]
        for start in range(0, len(ids), 500):
            db.execute(delete(model).where(model.id.in_(ids[start:start + 500])))
    db.commit()
    log.info("Weekly wipe before %s: %s (backup %s)", cutoff.isoformat(timespec="minutes"),
             result["deleted"], result["backup"])
    return result


@invalidates
def restore(db: Session, path: Path) -> dict:
    """Put a backup's rows back. Rows that already exist are left alone."""
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        saved = json.load(handle)
    restored = {}
    for model in TABLES:
        table = model.__table__
        present = set(db.execute(select(table.c.id).execution_options(all_news=True)).scalars())
        dates = [c.name for c in table.columns if isinstance(c.type, DateTime)]
        rows = [r for r in saved.get(model.__tablename__, []) if r["id"] not in present]
        for row in rows:
            for name in dates:
                if row.get(name):
                    row[name] = datetime.fromisoformat(row[name])
        if rows:
            db.execute(insert(table), rows)
        restored[model.__tablename__] = len(rows)
    hashes = [r["content_hash"] for r in saved.get("news_items", [])]
    for start in range(0, len(hashes), 500):
        db.execute(delete(WipedStory).where(WipedStory.content_hash.in_(hashes[start:start + 500])))
    db.commit()
    return restored


def wipe_job() -> dict:
    from .db import SessionLocal

    if not settings.weekly_wipe_enabled:
        return {"enabled": False}
    db = SessionLocal()
    try:
        return wipe(db)
    finally:
        db.close()


if __name__ == "__main__":
    from .db import SessionLocal, init_db

    init_db()
    session = SessionLocal()
    if sys.argv[1:2] == ["restore"] and len(sys.argv) == 3:
        print(restore(session, Path(sys.argv[2])))
    elif sys.argv[1:] == ["preview"]:
        print(wipe(session, dry_run=True))
    else:
        sys.exit("usage: python -m app.weekly_wipe preview | restore <backup file>")
