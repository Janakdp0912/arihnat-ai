"""Seven-day retention: cutoff maths and the purge path."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest

from app.retention import market_cutoff


def test_cutoff_india_uses_ist_midnight():
    # 12:00 UTC on 26 Nov 2026 is 17:30 IST. Keep 20-26 Nov, drop 19 Nov.
    cutoff = market_cutoff("INDIA", datetime(2026, 11, 26, 12, 0, tzinfo=timezone.utc))
    assert cutoff == datetime(2026, 11, 19, 18, 30)  # 20 Nov 00:00 IST in UTC


def test_cutoff_us_uses_new_york_midnight():
    # 12:00 UTC is 07:00 EST. Keep 20-26 Nov, drop 19 Nov.
    cutoff = market_cutoff("US", datetime(2026, 11, 26, 12, 0, tzinfo=timezone.utc))
    assert cutoff == datetime(2026, 11, 20, 5, 0)  # 20 Nov 00:00 EST in UTC


def test_cutoff_accepts_naive_utc():
    aware = market_cutoff("INDIA", datetime(2026, 11, 26, 12, 0, tzinfo=timezone.utc))
    naive = market_cutoff("INDIA", datetime(2026, 11, 26, 12, 0))
    assert aware == naive


def test_markets_do_not_share_a_cutoff():
    moment = datetime(2026, 11, 26, 12, 0, tzinfo=timezone.utc)
    assert market_cutoff("INDIA", moment) != market_cutoff("US", moment)


# --------------------------------------------------------------------------- #
# Database round trip
# --------------------------------------------------------------------------- #
def _db_ready() -> bool:
    try:
        from sqlalchemy import text

        from app.db import SessionLocal

        db = SessionLocal()
        try:
            db.execute(text("SELECT 1"))
        finally:
            db.close()
        return True
    except Exception:  # noqa: BLE001
        return False


pytestmark_db = pytest.mark.skipif(not _db_ready(), reason="PostgreSQL not reachable")


@pytestmark_db
def test_purge_removes_expired_news_children_and_references():
    from app.db import Base, SessionLocal, engine
    from app.models import Generation, NewsAgentSummary, NewsItem, NewsView
    from app.retention import prune_references, purge_market

    Base.metadata.create_all(bind=engine)
    marker = uuid.uuid4().hex
    db = SessionLocal()
    generation_id = None
    try:
        item = NewsItem(
            source_key="retention-test",
            source_name="test",
            url=f"https://example.com/{marker}",
            title="Old story",
            body="",
            market="INDIA",
            published_at=datetime(2020, 1, 1),
            fetched_at=datetime(2020, 1, 1),
            content_hash=marker,
            is_demo=False,
        )
        db.add(item)
        db.commit()
        db.refresh(item)
        item_id = item.id

        db.add(NewsView(news_item_id=item_id))
        db.add(NewsAgentSummary(news_item_id=item_id, summary="old"))
        generation = Generation(
            range="today", limit=1, market="INDIA", item_ids=[item_id, 999_999_999]
        )
        db.add(generation)
        db.commit()
        db.refresh(generation)
        generation_id = generation.id

        # A dry run must not touch anything.
        preview = purge_market(db, "INDIA", datetime(2020, 1, 2), dry_run=True)
        assert preview["news"] == 1
        db.expire_all()
        assert db.get(NewsItem, item_id) is not None

        counts = purge_market(db, "INDIA", datetime(2020, 1, 2))
        assert counts["news"] == 1
        assert counts["views"] == 1
        assert counts["summaries"] == 1

        db.expire_all()
        assert db.get(NewsItem, item_id) is None
        assert db.get(Generation, generation_id).item_ids == [item_id, 999_999_999]

        prune_references(db)
        db.expire_all()
        assert db.get(Generation, generation_id).item_ids == []

        # A second purge finds nothing: the job is idempotent.
        assert purge_market(db, "INDIA", datetime(2020, 1, 2))["news"] == 0
    finally:
        if generation_id is not None:
            row = db.get(Generation, generation_id)
            if row is not None:
                db.delete(row)
                db.commit()
        db.close()


@pytestmark_db
def test_purge_refuses_a_future_cutoff():
    from datetime import timedelta

    from app.db import SessionLocal
    from app.retention import purge_market

    db = SessionLocal()
    try:
        with pytest.raises(ValueError):
            purge_market(db, "INDIA", datetime.utcnow() + timedelta(days=1))
    finally:
        db.close()


@pytestmark_db
def test_demo_rows_are_never_deleted():
    from app.db import Base, SessionLocal, engine
    from app.models import NewsItem
    from app.retention import purge_market

    Base.metadata.create_all(bind=engine)
    marker = uuid.uuid4().hex
    db = SessionLocal()
    try:
        item = NewsItem(
            source_key="retention-demo",
            source_name="demo",
            url=f"https://example.com/{marker}",
            title="Demo story",
            body="",
            market="INDIA",
            published_at=datetime(2020, 1, 1),
            fetched_at=datetime(2020, 1, 1),
            content_hash=marker,
            is_demo=True,
        )
        db.add(item)
        db.commit()
        db.refresh(item)
        item_id = item.id

        assert purge_market(db, "INDIA", datetime(2020, 1, 2))["news"] == 0
        db.expire_all()
        assert db.get(NewsItem, item_id) is not None

        db.delete(db.get(NewsItem, item_id))
        db.commit()
    finally:
        db.close()
