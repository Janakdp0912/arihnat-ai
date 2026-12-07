import asyncio

from app import news_poller, sources
from app.sources import Feed, fetch_feed

DIRECT = Feed("d", "Livemint", "INDIA", "https://www.livemint.com/rss/markets", "news")
SEARCH = Feed("g", "Search", "US", "https://news.google.com/rss/search?q=x", "news")


def test_intervals_depend_on_source_and_market():
    assert news_poller.interval_for(DIRECT, {"INDIA"}) == news_poller.DIRECT_OPEN
    assert news_poller.interval_for(DIRECT, set()) == news_poller.DIRECT_CLOSED
    assert news_poller.interval_for(SEARCH, {"US"}) == news_poller.SEARCH_OPEN
    assert news_poller.interval_for(SEARCH, {"INDIA"}) == news_poller.SEARCH_CLOSED


def test_due_feeds_spread_first_polls_then_follow_the_clock(monkeypatch):
    monkeypatch.setattr(news_poller, "_last_polled", {})
    now = 10_000.0
    # First sight: a random start inside the interval, so not all fire at once.
    monkeypatch.setattr(news_poller.random, "uniform", lambda a, b: 30)
    assert news_poller.due_feeds([DIRECT], {"INDIA"}, now) == []
    assert news_poller.due_feeds([DIRECT], {"INDIA"}, now + 30) == [DIRECT]
    assert news_poller.due_feeds([DIRECT, SEARCH], {"INDIA"}, now, force=True) == [DIRECT, SEARCH]


def test_searches_are_capped_per_tick_most_overdue_first(monkeypatch):
    monkeypatch.setattr(news_poller, "_last_polled", {})
    searches = [Feed(f"g{i}", "S", "US", f"https://news.google.com/rss/search?q={i}", "news") for i in range(10)]
    now = 50_000.0
    for i, feed in enumerate(searches):
        news_poller._last_polled[feed.url] = now - 1000 - i  # g9 is the most overdue
    due = news_poller.due_feeds([DIRECT, *searches], set(), now, force=True)
    assert due[0] is DIRECT
    assert [f.key for f in due[1:]] == ["g9", "g8", "g7", "g6"]


class _Resp:
    def __init__(self, status, text="", headers=None):
        self.status_code, self.text, self.headers = status, text, headers or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class _Client:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []

    async def get(self, url, **kwargs):
        self.calls.append((url, kwargs.get("headers") or {}))
        return self.responses.pop(0)


RSS = ("<rss><channel>"
       "<item><title>Older story about markets</title><link>https://x.test/old</link>"
       "<description>{body}</description><pubDate>Mon, 07 Dec 2026 08:00:00 GMT</pubDate></item>"
       "<item><title>Newest story about markets</title><link>https://x.test/new</link>"
       "<description>{body}</description><pubDate>Mon, 07 Dec 2026 18:00:00 GMT</pubDate></item>"
       "</channel></rss>").format(body="b" * 400)


def test_feed_reads_newest_first_and_uses_validators(monkeypatch):
    monkeypatch.setattr(sources, "_validators", {})
    feed = Feed("t", "T", "INDIA", "https://x.test/rss", "news")
    client = _Client([_Resp(200, RSS, {"etag": '"v1"'}), _Resp(304)])
    items = asyncio.run(fetch_feed(feed, client, limit=1))
    assert [i["title"] for i in items] == ["Newest story about markets"]
    # The second poll sends the validator and an unchanged feed returns nothing.
    assert asyncio.run(fetch_feed(feed, client)) == []
    assert client.calls[1][1] == {"If-None-Match": '"v1"'}


def test_slow_down_pauses_the_host(monkeypatch):
    monkeypatch.setattr(sources, "_host_pause", {})
    feed = Feed("t", "T", "US", "https://news.google.com/rss/search?q=y", "news")
    client = _Client([_Resp(429)])
    assert asyncio.run(fetch_feed(feed, client)) == []
    assert sources.host_paused(feed.url)
    # While paused the host is not asked again.
    assert asyncio.run(fetch_feed(feed, client)) == []
    assert len(client.calls) == 1


def test_known_and_disallowed_pages_are_not_read(monkeypatch):
    monkeypatch.setattr(sources, "_validators", {})
    thin = RSS.replace("b" * 400, "short")
    feed = Feed("t", "T", "INDIA", "https://x.test/rss2", "news")
    monkeypatch.setattr(sources, "_scrape_allowed", lambda url: url.endswith("/new"))
    client = _Client([_Resp(200, thin), _Resp(200, "<html><article><p>full text</p></article></html>")])
    asyncio.run(fetch_feed(feed, client, is_known=lambda url: False))
    # Only the allowed page was read; the robots-blocked one was not.
    assert [u for u, _ in client.calls] == ["https://x.test/rss2", "https://x.test/new"]

    client = _Client([_Resp(200, thin)])
    monkeypatch.setattr(sources, "_validators", {})
    asyncio.run(fetch_feed(feed, client, is_known=lambda url: True))
    assert [u for u, _ in client.calls] == ["https://x.test/rss2"]  # stored already: no page read
