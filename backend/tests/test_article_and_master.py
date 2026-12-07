"""Article reading, AI-call savings (twin headlines, unchanged rankings) and the NSE equity list."""

from datetime import datetime

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app import article_text, nse_master, tickers
from app.db import Base
from app import pipeline
from app.models import NewsItem, NewsSignal, Ticker
from app.pipeline import _reuse_twin_labels
from app.research import models as _research_models  # noqa: F401 - registers research tables


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Ticker(symbol="TATASTEEL", exchange="NSE", company_name="Tata Steel", market="INDIA",
                       aliases=["Tata Steel"]))
    session.commit()
    yield session
    session.close()


# --------------------------------------------------------------------------- #
# Article reading
# --------------------------------------------------------------------------- #
def test_clean_title_and_publisher():
    title = "Tata Steel posts record quarterly profit - Moneycontrol"
    assert article_text.clean_title(title) == "Tata Steel posts record quarterly profit"
    assert article_text.publisher_from_title(title) == "Moneycontrol"
    assert article_text.publisher_from_title("No suffix here") == ""


def test_pick_prefers_publisher_and_skips_social():
    title = "Tata Steel posts record quarterly profit - Moneycontrol"
    rows = [
        {"url": "https://x.com/someone/status/1", "title": "Tata Steel posts record quarterly profit"},
        {"url": "https://www.repost.example/tata", "title": "Tata Steel posts record quarterly profit"},
        {"url": "https://www.moneycontrol.com/news/tata", "title": "Tata Steel posts record quarterly profit"},
    ]
    row, sim = article_text.pick_result(title, "Moneycontrol", rows)
    assert row["url"].startswith("https://www.moneycontrol.com/")
    assert sim > 0.9


def test_pick_rejects_a_different_story():
    rows = [{"url": "https://www.moneycontrol.com/x", "title": "Infosys wins large deal from European bank"}]
    row, _ = article_text.pick_result("Tata Steel posts record profit", "Moneycontrol", rows)
    assert row is None


def test_blocked_page_keeps_snippet(monkeypatch):
    monkeypatch.setattr(article_text, "search_available", lambda: True)
    monkeypatch.setattr(article_text, "firecrawl_search", lambda *a, **k: [
        {"url": "https://www.moneycontrol.com/n", "title": "Tata Steel posts record profit",
         "description": "Tata Steel's net profit rose on higher volumes."},
    ])

    def refuse(*a, **k):
        raise article_text.FetchRefused("robots.txt disallows")

    monkeypatch.setattr(article_text, "fetch_public", refuse)
    result = article_text.read_article("Tata Steel posts record profit - Moneycontrol", "Moneycontrol")
    assert result["status"] == "blocked"
    assert "higher volumes" in result["text"]


# --------------------------------------------------------------------------- #
# Saving AI calls: duplicate headlines and unchanged rankings
# --------------------------------------------------------------------------- #
def _item(db, title="Tata Steel posts record quarterly profit on strong demand", url="https://e.com/a",
          market="INDIA"):
    item = NewsItem(source_key="t", source_name="T", url=url, title=title, market=market,
                    content_hash=url)
    db.add(item)
    db.commit()
    return item


def test_twin_headline_reuses_labels(db):
    steel = db.execute(select(Ticker)).scalars().first()
    first = _item(db, "Tata Steel posts record quarterly profit on strong demand - Moneycontrol")
    db.add(NewsSignal(news_item_id=first.id, ticker_id=steel.id, event_type="earnings", direction="up",
                      materiality="high", confidence=0.0, reasoning="Record profit.", source_kind="llm"))
    first.ai_checked_at = datetime.utcnow()
    db.commit()
    twin = _item(db, "Tata Steel posts record quarterly profit on strong demand - Livemint", "https://e.com/b")
    other = _item(db, "Tata Steel announces new plant in Odisha for steel output", "https://e.com/c")
    counts, remaining = _reuse_twin_labels(db, [twin, other])
    assert counts == {"items": 1, "signals": 1}
    assert [i.id for i in remaining] == [other.id]
    copied = db.execute(select(NewsSignal).where(NewsSignal.news_item_id == twin.id)).scalars().all()
    assert len(copied) == 1 and copied[0].direction == "up" and twin.ai_checked_at is not None


def test_twin_in_other_market_is_not_reused(db):
    first = _item(db, "Markets rally as inflation cools across major economies")
    first.ai_checked_at = datetime.utcnow()
    db.commit()
    twin = _item(db, "Markets rally as inflation cools across major economies", "https://e.com/b", "US")
    counts, remaining = _reuse_twin_labels(db, [twin])
    assert counts["items"] == 0 and remaining == [twin]


def test_unchanged_ranking_input_skips_the_ai(db, monkeypatch):
    steel = db.execute(select(Ticker)).scalars().first()
    item = _item(db)
    db.add(NewsSignal(news_item_id=item.id, ticker_id=steel.id, event_type="earnings", direction="up",
                      materiality="high", confidence=0.0, reasoning="Record profit.", source_kind="llm"))
    db.commit()
    calls = []

    def fake_rank(payload):
        calls.append(payload)
        return [{"symbol": "NSE:TATASTEEL", "direction": "up", "impact": "high", "reason": "Profit."}]

    monkeypatch.setattr(pipeline, "ai_available", lambda: True)
    monkeypatch.setattr(pipeline, "_llm_rankings", fake_rank)
    monkeypatch.setattr(pipeline, "_last_rank_input", "")
    pipeline.build_rankings(db)
    assert len(calls) == 1
    assert pipeline.build_rankings(db)["source_kind"] == "unchanged"
    assert len(calls) == 1


# --------------------------------------------------------------------------- #
# NSE equity list
# --------------------------------------------------------------------------- #
def _fake_rows(n=1000):
    rows = [{"SYMBOL": "OIL", "NAME OF COMPANY": "Oil India Limited", "ISIN NUMBER": "INE274J01014"},
            {"SYMBOL": "LANDMARK", "NAME OF COMPANY": "Landmark Cars Limited", "ISIN NUMBER": "INE559R01029"},
            {"SYMBOL": "TATASTEEL", "NAME OF COMPANY": "Tata Steel Limited", "ISIN NUMBER": "INE081A01020"}]
    rows += [{"SYMBOL": f"ZZ{i}", "NAME OF COMPANY": f"Filler Company {i} Limited", "ISIN NUMBER": ""}
             for i in range(n)]
    return rows


def test_master_load_keeps_curated_names(db, monkeypatch):
    monkeypatch.setattr(nse_master, "_download", _fake_rows)
    result = nse_master.load_nse_master(db)
    assert result["added"] == 1002
    steel = db.execute(select(Ticker).where(Ticker.symbol == "TATASTEEL")).scalars().one()
    assert steel.company_name == "Tata Steel"  # curated, not overwritten
    assert steel.isin == "INE081A01020"  # ISIN filled in
    oil = db.execute(select(Ticker).where(Ticker.symbol == "OIL")).scalars().one()
    assert oil.origin == "nse_master" and oil.aliases == ["Oil India"]


def test_master_load_refuses_a_short_file(db, monkeypatch):
    monkeypatch.setattr(nse_master, "_download", lambda: [])
    assert nse_master.load_nse_master(db)["loaded"] == 0


def test_master_tickers_match_strictly(db, monkeypatch):
    monkeypatch.setattr(nse_master, "_download", _fake_rows)
    nse_master.load_nse_master(db)

    def symbols(text):
        return {t.symbol for t in tickers.resolve_tickers(db, text, "INDIA")}

    assert "OIL" in symbols("OIL shares jump after gas discovery")
    assert "OIL" not in symbols("Crude oil prices fall on weak demand")
    assert "OIL" in symbols("Oil India reports higher output")
    assert "LANDMARK" in symbols("Landmark Cars opens new showroom")


# --------------------------------------------------------------------------- #
# Movers rebuild only after new labels; Reports search once a day
# --------------------------------------------------------------------------- #
def test_rankings_rebuild_only_after_new_labels(db, monkeypatch):
    from datetime import datetime, timedelta

    from app import pipeline
    from app.models import NewsSignal, Ranking

    calls = []
    monkeypatch.setattr(pipeline, "build_rankings", lambda db: calls.append(1) or {"rankings_created": 1})
    monkeypatch.setattr(pipeline, "_last_rank_attempt", None)
    assert pipeline.refresh_rankings_if_needed(db) is None  # no labels at all

    item = _item(db)
    steel = db.execute(select(Ticker)).scalars().first()
    db.add(NewsSignal(news_item_id=item.id, ticker_id=steel.id, source_kind="llm", event_type="results",
                      direction="up", materiality="high", confidence="high", reasoning="r",
                      created_at=datetime.utcnow() - timedelta(minutes=5)))
    db.commit()
    assert pipeline.refresh_rankings_if_needed(db) == {"rankings_created": 1}

    db.add(Ranking(ticker_id=steel.id, run_at=datetime.utcnow(), score=1, rank=1, source_kind="llm"))
    db.commit()
    assert pipeline.refresh_rankings_if_needed(db) is None  # idle pass: no AI call
    assert len(calls) == 1


def test_research_searches_once_a_day(db):
    from datetime import datetime, timedelta

    from app.research import runner
    from app.research.models import ResearchRun

    assert not runner.searched_recently(db)
    db.add(ResearchRun(trigger="schedule", status="ok", stats={"discover": {"searched": 0}}, errors=[]))
    db.commit()
    assert not runner.searched_recently(db)  # evening pass did not search
    db.add(ResearchRun(trigger="schedule", status="ok", stats={"discover": {"searched": 21}}, errors=[],
                       started_at=datetime.utcnow() - timedelta(hours=12)))
    db.commit()
    assert runner.searched_recently(db)
