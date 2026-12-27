import asyncio
from datetime import datetime

from app import news_poller, sources
from app.config import settings
from app.news_assistant import focus_feeds

FEEDS = {feed.key: feed for feed in sources.EXCHANGE_FEEDS}


def _item(key, title, detail, link="https://www.nseindia.com/list", published="27-Dec-2026 21:05:36"):
    return sources._exchange_item(FEEDS[key], {"title": title, "published": published}, title, link, detail)


def test_exchange_feeds_are_only_nse_and_bse():
    hosts = {feed.url.split("/")[2] for feed in sources.EXCHANGE_FEEDS}
    assert hosts == {"nsearchives.nseindia.com", "www.bseindia.com"}


def test_headline_and_india_time():
    item = _item("nse_announcements", "Acme Limited",
                 "Acme Limited has informed the Exchange regarding Allotment of Securities |SUBJECT: ESOP",
                 "https://nsearchives.nseindia.in/corporate/a.pdf")
    assert item["title"] == "Acme Limited: Allotment of Securities"
    assert item["url"].endswith("a.pdf")
    assert item["published_at"] == datetime(2026, 12, 27, 15, 35, 36)


def test_items_sharing_a_listing_link_stay_separate():
    one = _item("nse_corporate_actions", "Acme Limited - Ex-Date: 29-Dec-2026", "PURPOSE:BONUS 2:1 |FACE VALUE:2")
    two = _item("nse_corporate_actions", "Beta Limited - Ex-Date: 29-Dec-2026", "PURPOSE:BONUS 2:1 |FACE VALUE:2")
    assert one["title"] == "Acme Limited: BONUS 2:1 (Ex-Date: 29-Dec-2026)"
    assert one["url"] != two["url"]


def test_bse_scrip_code_is_dropped_and_empty_text_handled():
    item = _item("bse_announcements", "Acme Ltd (500001)", "", "https://www.bseindia.com/x.pdf")
    assert item["title"] == "Acme Ltd: Corporate announcement"


def test_no_searches_in_exchange_mode(monkeypatch):
    monkeypatch.setattr(settings, "news_sources", "exchanges")
    focus = {"companies": [{"name": "Acme", "market": "INDIA"}]}
    assert focus_feeds(focus, "ALL") == []
    assert asyncio.run(sources.preference_feeds("Reuters banks", "INDIA")) == []


def test_exchange_feeds_are_polled_every_few_seconds():
    for feed in sources.EXCHANGE_FEEDS:
        assert news_poller.interval_for(feed, {"INDIA"}) == 10
        assert news_poller.interval_for(feed, set()) == 30
