from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app import weekly_wipe
from app.models import Base, NewsItem, NewsSignal, PriceForecast, Ranking, Ticker, WipedStory
from app.pipeline import store_news_items

SUNDAY_NIGHT = datetime(2027, 1, 3, 18, 29, tzinfo=timezone.utc)  # 23:59 IST
FRIDAY_CLOSE = datetime(2027, 1, 1, 10, 0)  # 15:30 IST


def setup():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    db = Session(engine)
    ticker = Ticker(symbol="S", exchange="NSE", company_name="c", market="INDIA")
    for number, when in ((1, FRIDAY_CLOSE - timedelta(minutes=1)), (2, FRIDAY_CLOSE + timedelta(minutes=1))):
        item = NewsItem(id=number, source_key="nse_announcements", source_name="NSE", title="t",
                        url=f"https://x.test/story/{number}", market="INDIA", published_at=when,
                        content_hash=f"h{number}")
        item.signals = [NewsSignal(event_type="e", ticker=ticker)]
        db.add(item)
    db.add(Ranking(run_at=FRIDAY_CLOSE, ticker_id=1, rank=1))
    db.add(PriceForecast(news_item_id=1, symbol="S", exchange="NSE", direction="up",
                         horizon_days=1, base_price=1, base_date="2027-01-01"))
    db.commit()
    return db


def ids(db, column):
    return sorted(db.execute(select(column).execution_options(all_news=True)).scalars())


def test_friday_close_is_the_latest_one_passed():
    assert weekly_wipe.friday_close(SUNDAY_NIGHT) == FRIDAY_CLOSE
    friday_morning = datetime(2027, 1, 1, 5, 0, tzinfo=timezone.utc)
    assert weekly_wipe.friday_close(friday_morning) == FRIDAY_CLOSE - timedelta(days=7)


def test_preview_deletes_nothing(tmp_path):
    db = setup()
    assert weekly_wipe.wipe(db, SUNDAY_NIGHT, dry_run=True, folder=tmp_path)["deleted"]["news_items"] == 1
    assert ids(db, NewsItem.id) == [1, 2] and not list(tmp_path.iterdir())


def test_wipe_keeps_friday_close_onward_and_forecasts_and_can_be_undone(tmp_path):
    db = setup()
    result = weekly_wipe.wipe(db, SUNDAY_NIGHT, folder=tmp_path)
    assert ids(db, NewsItem.id) == [2] and ids(db, NewsSignal.news_item_id) == [2]
    assert ids(db, Ranking.id) == [] and len(ids(db, PriceForecast.id)) == 1
    again = store_news_items(db, [{"url": "https://x.test/story/1", "title": "t", "feed_key": "k",
                                   "source": "s", "body": "", "market": "INDIA", "published_at": None}])
    assert again["inserted"] == 1  # its hash differs from the fixture's made-up one

    weekly_wipe.restore(db, result["backup"])
    assert {1, 2} <= set(ids(db, NewsItem.id)) and len(ids(db, Ranking.id)) == 1
    assert ids(db, WipedStory.content_hash) == []


def test_a_wiped_story_does_not_come_back_from_the_feed(tmp_path):
    from app.pipeline import _hash

    db = setup()
    url = "https://x.test/story/1"
    db.execute(NewsItem.__table__.update().where(NewsItem.__table__.c.id == 1).values(content_hash=_hash(url)))
    db.commit()
    weekly_wipe.wipe(db, SUNDAY_NIGHT, folder=tmp_path)
    found = {"url": url, "title": "t", "feed_key": "k", "source": "s", "body": "",
             "market": "INDIA", "published_at": None}
    assert store_news_items(db, [found])["inserted"] == 0
