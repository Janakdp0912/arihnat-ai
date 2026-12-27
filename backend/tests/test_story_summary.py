from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import story_summary
from app.db import Base
from app.models import NewsAgentSummary, NewsItem


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def make_item(db, body="b" * 500):
    item = NewsItem(source_key="t", source_name="Wire", url="https://x.test/1", title="Infosys wins deal",
                    body=body, market="INDIA", content_hash="h1")
    db.add(item)
    db.commit()
    return item


def test_overview_and_key_points_are_stored_and_reused(db, monkeypatch):
    calls = []

    def fake(system, user, max_tokens, **kw):
        calls.append(user)
        return {"summary": "Infosys won a deal. It adds to orders.",
                "key_points": ["• Deal value $1 bn", "Deal value $1 bn", "", "Client not named"]}

    monkeypatch.setattr(story_summary, "complete_json", fake)
    item = make_item(db, body="The deal is worth $1 bn. " + "b" * 500)
    text, points, source = story_summary.summarise_full(db, item, [])
    assert source == "ai" and text.startswith("Infosys won")
    assert points == ["Deal value $1 bn", "Client not named"]  # cleaned and de-duplicated
    assert story_summary.summarise_full(db, item, [])[1] == points
    assert len(calls) == 1  # second open is served from storage


def test_old_format_and_grown_article_are_rewritten(db, monkeypatch):
    monkeypatch.setattr(story_summary, "complete_json",
                        lambda *a, **k: {"summary": "New overview.", "key_points": ["A fact"]})
    item = make_item(db, body="short body")
    db.add(NewsAgentSummary(news_item_id=item.id, summary="Old two sentences.", model="claude-haiku"))
    db.commit()
    assert story_summary.summarise_full(db, item, [])[0] == "New overview."  # old format replaced

    # The full article arrived later: the summary is written again from it.
    monkeypatch.setattr(story_summary, "complete_json",
                        lambda *a, **k: {"summary": "From the full article.", "key_points": []})
    item.body = "x" * 3000
    db.commit()
    assert story_summary.summarise_full(db, item, [])[0] == "From the full article."
    assert db.query(NewsAgentSummary).count() == 1


def test_without_ai_the_article_or_a_notice_is_shown(db, monkeypatch):
    monkeypatch.setattr(story_summary, "complete_json", lambda *a, **k: None)
    item = make_item(db, body="The company said orders rose sharply in the quarter. More text follows here.")
    text, points, source = story_summary.summarise_full(db, item, [])
    assert source == "article" and points == []


def test_current_checks_format():
    assert not story_summary._current(SimpleNamespace(summary="x", model="claude"), None)
    assert story_summary._current(SimpleNamespace(summary="x", model="detail-v2 b100 haiku"), None)


def test_a_figure_not_in_the_article_is_not_shown(db, monkeypatch):
    monkeypatch.setattr(story_summary, "complete_json", lambda *a, **k: {
        "summary": "Infosys won a deal. It is worth $3 bn.", "key_points": ["Deal value $3 bn"]})
    text, points, _ = story_summary.summarise_full(db, make_item(db), [])
    assert text == "Infosys won a deal." and points == []
