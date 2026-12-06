"""AI-only labelling: stories, ranking, morning list and the chat focus.

The model is replaced by a fake ``complete_json`` so these run offline and
check what the server does with the model's answers: accept only real
tickers and evidence, mark items checked, and never fall back to rules.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app import morning, pipeline
from app.db import Base
from app.models import BrokerageAction, BrokerageReport, BrokerageSource, NewsItem, NewsSignal, Ranking, Ticker
from app.news_assistant import matches_focus, parse_focus


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Ticker(symbol="TATAMOTORS", exchange="NSE", company_name="Tata Motors",
                       market="INDIA", aliases=["Tata Motors"], sector="Auto"))
    session.commit()
    yield session
    session.close()


def _story(db, title, body="", hours=1):
    item = NewsItem(source_key="test", source_name="Reuters", url=f"https://x/{title}",
                    title=title, body=body, market="INDIA", content_hash=title,
                    published_at=datetime.utcnow() - timedelta(hours=hours))
    db.add(item)
    db.commit()
    return item


def _fake_ai(monkeypatch, module, answer):
    calls = []

    def fake(system, user, max_tokens=0):
        calls.append(user)
        return answer(user) if callable(answer) else answer

    monkeypatch.setattr(module, "complete_json", fake)
    monkeypatch.setattr(module, "ai_available", lambda: True)
    return calls


def test_stories_get_ai_labels_and_are_marked_checked(db, monkeypatch):
    first = _story(db, "Tata Motors wins large EV bus order")
    second = _story(db, "Sensex ends flat in choppy trade")
    _fake_ai(monkeypatch, pipeline, {"stories": [
        {"id": first.id, "tickers": ["TATAMOTORS"], "event_type": "order_contract",
         "sentiment": "Bullish", "impact": "high", "confidence": "high", "reason": "Big order."},
        {"id": second.id, "tickers": [], "company": "", "event_type": "other",
         "sentiment": "Neutral", "impact": "low", "confidence": "medium", "reason": "Market wrap."},
    ]})
    result = pipeline.classify_news_items(db)
    signals = db.execute(select(NewsSignal)).scalars().all()
    assert result["llm_classifications"] == 2
    assert len(signals) == 1
    assert (signals[0].direction, signals[0].materiality, signals[0].source_kind) == ("up", "high", "llm")
    db.refresh(first)
    db.refresh(second)
    assert first.ai_checked_at and second.ai_checked_at
    # Checked stories are never sent to the model again.
    assert pipeline.classify_news_items(db)["items_scanned"] == 0


def test_invented_ticker_is_ignored(db, monkeypatch):
    story = _story(db, "Tata Motors shares rise")
    _fake_ai(monkeypatch, pipeline, {"stories": [
        {"id": story.id, "tickers": ["MADEUP"], "company": "Imaginary Corp",
         "sentiment": "Bullish", "impact": "high"},
    ]})
    monkeypatch.setattr(pipeline, "resolve_equity", lambda name, market: None)
    pipeline.classify_news_items(db)
    assert db.execute(select(NewsSignal)).scalars().all() == []


def test_company_confirmed_by_listing_search_is_linked(db, monkeypatch):
    story = _story(db, "Sprinklr shares fall after guidance cut")
    _fake_ai(monkeypatch, pipeline, {"stories": [
        {"id": story.id, "tickers": [], "company": "Sprinklr", "sentiment": "Bearish", "impact": "medium"},
    ]})
    monkeypatch.setattr(pipeline, "resolve_equity", lambda name, market: {
        "symbol": "CXM", "exchange": "NYSE", "name": "Sprinklr, Inc.",
    } if name == "Sprinklr" else None)
    pipeline.classify_news_items(db)
    linked = db.execute(select(Ticker.symbol).join(NewsSignal, NewsSignal.ticker_id == Ticker.id)).scalars().all()
    assert linked == ["CXM"]


def test_failed_ai_call_leaves_story_pending(db, monkeypatch):
    story = _story(db, "Tata Motors Q3 results")
    _fake_ai(monkeypatch, pipeline, None)
    pipeline.classify_news_items(db)
    db.refresh(story)
    assert story.ai_checked_at is None
    assert story.ai_attempts == 1
    assert db.execute(select(NewsSignal)).scalars().all() == []


def test_no_ai_means_no_labels_at_all(db, monkeypatch):
    _story(db, "Tata Motors wins order")
    monkeypatch.setattr(pipeline, "ai_available", lambda: False)
    assert pipeline.classify_news_items(db)["ai"] == "unavailable"
    assert pipeline.build_rankings(db)["source_kind"] == "pending"


def _labelled(db):
    story = _story(db, "Tata Motors wins order")
    ticker = db.execute(select(Ticker)).scalars().first()
    db.add(NewsSignal(news_item_id=story.id, ticker_id=ticker.id, event_type="order_contract",
                      direction="up", materiality="high", confidence="high",
                      reasoning="Order.", source_kind="llm"))
    db.commit()
    return story


def test_ranking_keeps_previous_run_when_ai_fails(db, monkeypatch):
    _labelled(db)
    _fake_ai(monkeypatch, pipeline, None)
    assert pipeline.build_rankings(db)["rankings_created"] == 0
    assert db.execute(select(Ranking)).scalars().all() == []


def test_ranking_uses_ai_order_and_impact(db, monkeypatch):
    story = _labelled(db)
    _fake_ai(monkeypatch, pipeline, {"rankings": [
        {"symbol": "NSE:TATAMOTORS", "direction": "up", "impact": "high",
         "confidence": "high", "reasoning": "Order win.", "evidence_ids": [story.id, 99999]},
        {"symbol": "NSE:NOTREAL", "direction": "up"},
    ]})
    pipeline.build_rankings(db)
    rows = db.execute(select(Ranking)).scalars().all()
    assert len(rows) == 1
    assert (rows[0].impact, rows[0].source_kind, rows[0].evidence_ids) == ("high", "llm", [story.id])


def test_morning_cites_only_stored_evidence(db, monkeypatch):
    _labelled(db)
    signal = db.execute(select(NewsSignal)).scalars().first()
    _fake_ai(monkeypatch, morning, {"items": [
        {"symbol": "NSE:TATAMOTORS", "direction": "up", "impact": "medium",
         "why": "Fresh order.", "evidence": [f"n{signal.id}", "n424242"]},
    ]})
    result = morning.build_morning_list(db, "ALL")
    assert result["items"] == 1
    run = db.execute(select(morning.MorningRun)).scalars().first()
    item = run.items[0]
    assert item.impact == "medium" and item.probability == 0.0
    assert [r["kind"] for r in item.reasons] == ["ai", "news"]


def test_brokerage_report_without_rating_is_checked_once(db, monkeypatch):
    source = BrokerageSource(name="Jefferies calls", market="INDIA", access_mode="public", query="q")
    db.add(source)
    db.flush()
    report = BrokerageReport(source_id=source.id, title="Jefferies on Tata Motors",
                             url="https://x/r", summary="Commentary only.", content_hash="r1")
    db.add(report)
    db.commit()
    calls = _fake_ai(monkeypatch, pipeline, {"actions": []})
    pipeline.analyze_brokerage_reports(db)
    pipeline.analyze_brokerage_reports(db)
    db.refresh(report)
    assert report.ai_checked_at is not None
    assert len(calls) == 1
    assert db.execute(select(BrokerageAction)).scalars().all() == []


# --------------------------------------------------------------------------- #
# Chat focus
# --------------------------------------------------------------------------- #
def test_focus_validation_drops_unknown_publishers_and_junk():
    focus = parse_focus({
        "companies": [{"name": "Tata Motors Limited", "symbol": "TATAMOTORS", "verified": True}],
        "topics": ["EV sales"],
        "publishers": ["reuters", "evil.example"],
    })
    assert focus["publishers"] == ["reuters"]
    assert focus["label"] == "Tata Motors Limited, EV sales · Reuters"
    assert parse_focus("not json") is None
    assert parse_focus({"companies": [], "topics": []}) is None


def test_focus_matches_company_name_or_symbol():
    focus = parse_focus({"companies": [{"name": "Tata Motors Ltd", "symbol": "TATAMOTORS"}]})
    assert matches_focus(focus, "Tata Motors launches new EV", set())
    assert matches_focus(focus, "Auto stocks rally", {"TATAMOTORS"})
    assert not matches_focus(focus, "Tata Steel output rises", set())


def test_focus_topic_and_publisher_narrow_further():
    focus = parse_focus({
        "companies": [{"name": "Tata Motors"}], "topics": ["EV"], "publishers": ["reuters"],
    })
    assert matches_focus(focus, "Tata Motors EV sales jump", set(), "Reuters")
    assert not matches_focus(focus, "Tata Motors diesel sales jump", set(), "Reuters")
    assert not matches_focus(focus, "Tata Motors EV sales jump", set(), "Some Blog")
