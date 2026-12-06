from app.routes import _diversify_feed_sources, _keywords_match, _matches, _parse_keywords
from app.schemas import FeedItemOut


def item(title: str, brief: str = "", tickers=None) -> FeedItemOut:
    return FeedItemOut(
        id=1, kind="news", title=title, url="", source_name="Test",
        published_at=None, market="INDIA", brief=brief,
        tickers=tickers or [],
    )


def test_parse_keywords_compacts_and_dedupes():
    terms = _parse_keywords("Block deal, Buyback, block-deal, MoU")
    assert terms == ["blockdeal", "buyback", "mou"]


def test_keyword_matches_plain_category_and_compound_words():
    assert _keywords_match(item("Company announces block deal"), ["blockdeal"])
    assert _keywords_match(item("Board approves buyback of shares"), ["Buyback"])
    assert _keywords_match(item("Joint venture signed for new plant"), ["Jointventure"])


def test_short_acronyms_do_not_match_inside_other_words():
    assert not _keywords_match(item("The company filed its compliance report"), ["PLI"])
    assert not _keywords_match(item("A routine annual report"), ["IPO"])
    assert _keywords_match(item("PLI incentive approved for the plant"), ["PLI"])


def test_category_filter_is_or_matched():
    assert _keywords_match(item("Q2 earnings beat estimates"), ["Earnings", "Guidance"])
    assert _keywords_match(item("Guidance raised for FY27"), ["Earnings", "Guidance"])
    assert not _keywords_match(item("Board names a new auditor"), ["Earnings", "Guidance"])


def test_matches_keeps_legacy_event_type_filter():
    ticker = {
        "symbol": "ABC", "exchange": "NSE", "company_name": "ABC Ltd",
        "market": "INDIA", "event_type": "buyback", "direction": "up",
        "materiality": "high", "confidence": "high", "reasoning": "test",
    }

    feed = item("Buyback announced", tickers=[ticker])
    assert _matches(feed, "", "buyback")
    assert not _matches(feed, "", "earnings")
    assert _matches(feed, "", "all", ["Buyback"])
    assert not _matches(feed, "", "all", ["Dividend"])


def test_feed_source_diversity_prevents_one_publisher_filling_the_list():
    feeds = []
    for source, count in (
        ("NSE announcements", 8),
        ("Reuters", 2),
        ("CNBC TV18", 2),
        ("Moneycontrol", 2),
    ):
        feeds.extend(item(f"{source} story {index}") for index in range(count))
        for story in feeds[-count:]:
            story.source_name = source

    selected = _diversify_feed_sources(feeds, 8)
    publishers = [story.source_name for story in selected]
    assert publishers.count("NSE announcements") == 2
    assert len(set(publishers)) == 4
    assert [story.title for story in selected] == [
        feeds[index].title for index in (0, 1, 8, 9, 10, 11, 12, 13)
    ]
