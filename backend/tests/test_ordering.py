from datetime import datetime, timedelta

from app.routes import _ordered_for_range
from app.schemas import FeedItemOut


def feed(identifier: int, title: str, published_at: datetime) -> FeedItemOut:
    return FeedItemOut(
        id=identifier, kind="news", title=title, url="", source_name="Test",
        published_at=published_at, market="INDIA", brief="", tickers=[],
    )


def sample():
    now = datetime.utcnow()
    return [
        feed(1, "newest", now - timedelta(hours=1)),
        feed(2, "oldest", now - timedelta(hours=20)),
        feed(3, "middle", now - timedelta(hours=8)),
    ]


def test_24_hours_reads_oldest_to_newest():
    ordered = _ordered_for_range(sample(), "1d")
    assert [item.title for item in ordered] == ["oldest", "middle", "newest"]


def test_three_and_seven_days_stay_forward():
    assert [i.title for i in _ordered_for_range(sample(), "3d")] == ["oldest", "middle", "newest"]
    assert [i.title for i in _ordered_for_range(sample(), "7d")] == ["oldest", "middle", "newest"]


def test_today_and_live_session_stay_newest_first():
    assert [i.title for i in _ordered_for_range(sample(), "today")] == ["newest", "middle", "oldest"]
    assert [i.title for i in _ordered_for_range(sample(), "session")] == ["newest", "middle", "oldest"]


def test_a_capped_window_keeps_the_newest_stories(monkeypatch):
    """A 7-day list that cannot fit everything must lose old stories, not today's."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app import routes
    from app.db import Base
    from app.models import NewsItem

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    start = datetime.utcnow() - timedelta(days=5)
    with Session(engine) as db:
        for n in range(40):
            db.add(NewsItem(
                title=f"Company number {n} wins a large new order", url=f"https://x/{n}", body="",
                source_key="t", source_name=f"Source {n}", market="INDIA", content_hash=str(n),
                published_at=start + timedelta(hours=n),
            ))
        db.commit()
        items = routes._build_feed(db, "7d", 5, "INDIA", "", "all")
    assert [i.title.split()[2] for i in items] == ["35", "36", "37", "38", "39"]
