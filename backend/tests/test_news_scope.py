import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Base, NewsItem, NewsSignal, Ticker


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        for number, key in enumerate(("nse_announcements", "bse_announcements", "us_yahoo", "focus_0"), 1):
            item = NewsItem(id=number, source_key=key, source_name=key, url="u", title=key,
                            market="INDIA", content_hash=str(number))
            item.signals = [NewsSignal(event_type="e", ticker=Ticker(
                symbol=key, exchange="NSE", company_name=key, market="INDIA"))]
            session.add(item)
        session.commit()
        session.expunge_all()
        yield session


def test_only_exchange_stories_can_be_read(db, monkeypatch):
    monkeypatch.setattr(settings, "news_sources", "exchanges")
    assert [i.id for i in db.execute(select(NewsItem).order_by(NewsItem.id)).scalars()] == [1, 2]
    assert db.execute(select(func.count()).select_from(NewsItem)).scalar() == 2
    assert sorted(db.execute(select(NewsItem.id)).scalars()) == [1, 2]
    joined = select(NewsSignal.news_item_id).join(NewsItem, NewsSignal.news_item_id == NewsItem.id)
    assert sorted(db.execute(joined).scalars()) == [1, 2]
    assert db.get(NewsItem, 3) is None


def test_maintenance_and_all_mode_see_everything(db, monkeypatch):
    monkeypatch.setattr(settings, "news_sources", "exchanges")
    everything = select(NewsItem.id).execution_options(all_news=True)
    assert len(db.execute(everything).all()) == 4
    monkeypatch.setattr(settings, "news_sources", "all")
    assert db.execute(select(func.count()).select_from(NewsItem)).scalar() == 4
