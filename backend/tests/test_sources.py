import asyncio
from urllib.parse import unquote

from app import sources


def test_india_news_pool_has_multiple_trusted_publishers():
    india = [feed for feed in sources.NEWS_FEEDS if feed.market == "INDIA"]
    names = {feed.name for feed in india}

    assert "NSE announcements" in names
    assert "Reuters India markets" in names
    assert "CNBC TV18 India" in names
    assert "Moneycontrol India" in names
    assert "The Hindu BusinessLine" in names
    assert len(india) >= 15


def test_browsing_preference_is_scoped_to_approved_publishers(monkeypatch):
    monkeypatch.setattr(
        sources,
        "complete_json",
        lambda *_args, **_kwargs: {
            "topics": ["Indian banks"],
            "publishers": ["reuters", "cnbc tv18"],
        },
    )

    feeds = asyncio.run(
        sources.preference_feeds("Prefer Reuters and CNBC TV18 for Indian banks", "INDIA")
    )

    assert len(feeds) == 1
    query = unquote(feeds[0].url)
    assert "site:reuters.com" in query
    assert "site:cnbctv18.com" in query
    assert "Indian banks" in query
    assert "127.0.0.1" not in query
