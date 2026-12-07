import asyncio

from app import feed_cache
from app.news_assistant import _chat_cache_key, _fetch_key
from app.sources import _is_aggregator, fetch_feed, Feed


def test_feed_cache_hits_then_clears_on_bump():
    feed_cache.bump()
    key = feed_cache.make_key("7d", 10, "ALL")
    assert feed_cache.get(key) is None
    feed_cache.put(key, [1, 2, 3])
    assert feed_cache.get(key) == [1, 2, 3]
    feed_cache.bump("test")
    assert feed_cache.get(key) is None


def test_invalidates_decorator_clears_even_when_the_function_fails():
    key = feed_cache.make_key("x")
    feed_cache.put(key, [1])

    @feed_cache.invalidates
    def boom():
        raise ValueError("no")

    try:
        boom()
    except ValueError:
        pass
    assert feed_cache.get(key) is None


def test_cached_list_is_a_copy():
    key = feed_cache.make_key("copy")
    feed_cache.put(key, [1])
    feed_cache.get(key).append(2)
    assert feed_cache.get(key) == [1]


def test_chat_cache_only_for_timeless_first_questions():
    assert _chat_cache_key("What is a buyback?", []) == _chat_cache_key("what is a  buyback", [])
    assert _chat_cache_key("What is a buyback?", [{"role": "user", "text": "hi"}]) is None
    for text in ("What is the Nifty today?", "Reliance share price", "latest news on TCS", "is the market open"):
        assert _chat_cache_key(text, []) is None


def test_fetch_key_ignores_order_and_case():
    a = {"companies": [{"name": "Tata Steel", "exchange": "NSE", "symbol": "TATASTEEL"},
                       {"name": "Infosys", "exchange": "NSE", "symbol": "INFY"}]}
    b = {"companies": list(reversed(a["companies"]))}
    assert _fetch_key(a, "ALL") == _fetch_key(b, "ALL")
    assert _fetch_key(a, "ALL") != _fetch_key(a, "US")


def test_google_news_links_are_never_fetched_for_article_text():
    assert _is_aggregator("https://news.google.com/rss/articles/CBMi123")
    assert not _is_aggregator("https://www.livemint.com/market/story.html")

    class Client:
        def __init__(self):
            self.urls = []

        async def get(self, url, **kwargs):
            self.urls.append(url)

            class R:
                status_code = 200
                headers: dict = {}
                text = ("<rss><channel><item><title>Tata Steel gains</title>"
                        "<link>https://news.google.com/rss/articles/CBMi123</link>"
                        "<description>short</description></item></channel></rss>")

                def raise_for_status(self):
                    pass
            return R()

    client = Client()
    items = asyncio.run(fetch_feed(Feed("k", "n", "INDIA", "https://feed.example/rss", "news"), client))
    assert len(items) == 1
    assert client.urls == ["https://feed.example/rss"]  # the article link was not requested
