"""Firecrawl candidates must be current, article-like and safe to store."""

from datetime import datetime, timezone

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.analytics import headline_subject, news_with_signals
from app.db import Base
from app.firecrawl_news import _article_date, _body, _candidate, _canonical_url, _deduplicate, firecrawl_credentials
from app.models import NewsItem, NewsSignal, Ticker
from app import pipeline


NOW = datetime(2026, 11, 30, 10, 0, tzinfo=timezone.utc)


def test_candidate_accepts_recent_trusted_stock_story():
    item = _candidate({
        "title": "BEML secures a major order for mining equipment; shares rise",
        "url": "https://www.moneycontrol.com/news/business/beml-order?utm_source=search",
        "date": "2 hours ago",
    }, "INDIA", NOW)

    assert item is not None
    assert item["published_at"] == datetime(2026, 11, 30, 8, 0)
    assert item["url"].endswith("/beml-order")


def test_candidate_rejects_static_pages_old_news_and_untrusted_hosts():
    base = {
        "title": "BEML wins an order and shares rise after earnings",
        "url": "https://www.moneycontrol.com/news/business/beml-order",
        "date": "2 hours ago",
    }
    assert _candidate({**base, "title": "BEML Share Price Today Live NSE"}, "INDIA", NOW) is None
    assert _candidate({**base, "date": "8 days ago"}, "INDIA", NOW) is None
    assert _candidate({**base, "url": "https://www.facebook.com/post/beml"}, "INDIA", NOW) is None


def test_url_and_headline_deduplication():
    assert _canonical_url("https://Example.com/story/?utm_campaign=x&id=3#top") == "https://example.com/story?id=3"
    rows = [
        {"url": "https://one.example/a", "title": "Company wins a large railway contract"},
        {"url": "https://two.example/b", "title": "Company wins a large railway contract!"},
    ]
    assert len(_deduplicate(rows)) == 1
    different_wording = [
        {"url": "https://one.example/a", "title": "RailTel Share Price Rises After Securing 145 Crore Northern Railway Order"},
        {"url": "https://two.example/b", "title": "RailTel Wins 145 Crore Northern Railway Order"},
    ]
    assert len(_deduplicate(different_wording)) == 1


def test_scraped_markdown_becomes_readable_article_text():
    markdown = "# Headline\n\n[Read more](https://example.com)\n\nThe company won a large railway order and said delivery will begin next quarter.\n"
    assert _body(markdown, "") == "The company won a large railway order and said delivery will begin next quarter."
    with_navigation = "Market ticker and navigation links for other companies.\n\n# BEML wins a railway order\n\nBEML said its new contract is for mining equipment."
    assert _body(with_navigation, "", "BEML wins a railway order").startswith("BEML wins a railway order")


def test_publisher_date_exposes_stale_search_result():
    markdown = "# Cyient buyback\nPublished on 23 Jul 2026, 07:24 PM\n"
    assert _article_date(markdown, {}) == datetime(2026, 7, 23)


def test_local_switch_disables_firecrawl_without_changing_rss(monkeypatch):
    monkeypatch.setenv("FIRECRAWL_GENERATE_ENABLED", "false")
    assert firecrawl_credentials() == ""


def test_firecrawl_classification_ignores_unrelated_site_navigation(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(pipeline, "resolve_equity", lambda subject, market: {
        "symbol": "BEML", "exchange": "NSE", "name": "BEML Limited",
    } if subject == "BEML" and market == "INDIA" else None)
    # The AI tries to tag a company that only appears in site navigation; the
    # server must keep only the headline subject's candidate.
    monkeypatch.setattr(pipeline, "ai_available", lambda: True)
    monkeypatch.setattr(pipeline, "complete_json", lambda system, user, max_tokens=0: {
        "stories": [{"id": 1, "tickers": ["BEML", "HINDUNILVR"], "sentiment": "Bullish",
                     "impact": "medium", "event_type": "order_contract", "reason": "Order."}],
    })

    with Session(engine) as db:
        db.add(Ticker(symbol="HINDUNILVR", exchange="NSE", company_name="Hindustan Unilever", market="INDIA", aliases=[]))
        item = NewsItem(
            source_key="firecrawl_news", source_name="example.com · Firecrawl",
            title="BEML Secures 320 Crore Coal India Order; Shares Rise",
            body="Navigation: Hindustan Unilever shares. Article: BEML won an order.",
            url="https://example.com/beml", market="INDIA", content_hash="test-beml",
            published_at=NOW.replace(tzinfo=None),
        )
        db.add(item)
        db.commit()
        result = pipeline.classify_news_items(db, only_ids=[item.id])
        linked = db.execute(select(Ticker.symbol).join(NewsSignal, NewsSignal.ticker_id == Ticker.id)).scalars().all()

    assert result["signals_created"] == 1
    assert linked == ["BEML"]
    assert headline_subject("‘Deal dilutive’: HSBC downgrades Tata Steel to Hold") == "Tata Steel"


def test_article_view_hides_counterparty_ticker_instead_of_showing_wrong_chart():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        coal = Ticker(symbol="COALINDIA", exchange="NSE", company_name="Coal India", market="INDIA", aliases=["coal india"])
        item = NewsItem(
            source_key="rss", source_name="Example",
            title="BEML Secures 320 Crore Coal India Order; Shares Rise",
            body="BEML won the order from Coal India.", url="https://example.com/order",
            market="INDIA", content_hash="test-counterparty",
            published_at=NOW.replace(tzinfo=None),
        )
        db.add_all([coal, item])
        db.flush()
        db.add(NewsSignal(news_item_id=item.id, ticker_id=coal.id, event_type="order_contract", direction="up", materiality="high", confidence="medium"))
        db.commit()
        assert news_with_signals(db, item) == []
