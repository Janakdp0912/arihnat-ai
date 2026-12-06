from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import monitor
from app.db import Base
from app.models import MonitorAlert, NewsItem


@pytest.fixture()
def db(monkeypatch):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    # The stock lookup needs the ticker table; an unknown name falls back to name matching.
    monkeypatch.setattr(monitor, "_focus", lambda db_, row: {
        "companies": [{"name": row.name, "symbol": row.symbol, "exchange": row.exchange,
                       "market": row.market, "aliases": [], "verified": True}],
        "topics": [], "publishers": [], "label": row.name,
    })
    yield session
    session.close()


def story(db, title, *, published_hours_ago=1, fetched=None, n=[0]):
    n[0] += 1
    item = NewsItem(
        source_key="t", source_name="Wire", url=f"https://example.com/{n[0]}", title=title, body="",
        market="INDIA", published_at=datetime.utcnow() - timedelta(hours=published_hours_ago),
        fetched_at=fetched or datetime.utcnow(), content_hash=f"h{n[0]}",
    )
    db.add(item)
    db.commit()
    return item


def test_follow_is_idempotent_and_limited(db):
    a = monitor.add_stock(db, {"name": "Tata Steel", "symbol": "TATASTEEL", "exchange": "NSE", "market": "INDIA"})
    b = monitor.add_stock(db, {"name": "Tata Steel", "symbol": "tatasteel", "exchange": "nse", "market": "INDIA"})
    assert a.id == b.id and len(monitor.list_stocks(db)) == 1
    for i in range(monitor.MAX_STOCKS - 1):
        monitor.add_stock(db, {"name": f"Company {i}", "symbol": f"C{i}", "exchange": "NSE"})
    with pytest.raises(ValueError):
        monitor.add_stock(db, {"name": "One too many", "symbol": "XTRA", "exchange": "NSE"})


def test_alert_only_for_new_recent_matching_stories(db):
    stock = monitor.add_stock(db, {"name": "Tata Steel", "symbol": "TATASTEEL", "exchange": "NSE", "market": "INDIA"})
    before = story(db, "Tata Steel old headline", fetched=stock.created_at - timedelta(hours=2))
    hit = story(db, "Tata Steel wins new order")
    story(db, "Infosys results beat estimates")                     # a different company
    story(db, "Tata Steel plant visit", published_hours_ago=96)     # too old to be news now
    result = monitor.scan(db)
    alerts = db.query(MonitorAlert).all()
    assert result["alerts"] == 1 and [a.news_item_id for a in alerts] == [hit.id]
    assert before.id not in {a.news_item_id for a in alerts}
    assert monitor.scan(db)["alerts"] == 0                           # no duplicate alert on the next run


def test_mark_read(db):
    stock = monitor.add_stock(db, {"name": "Tata Steel", "symbol": "TATASTEEL", "exchange": "NSE"})
    one = story(db, "Tata Steel A")
    story(db, "Tata Steel B")
    monitor.scan(db)
    assert monitor.unread_count(db) == 2
    assert monitor.mark_read(db, news_id=one.id) == 1
    assert monitor.unread_count(db) == 1
    monitor.mark_read(db)
    assert monitor.unread_count(db) == 0
    assert stock.id
