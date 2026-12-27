from types import SimpleNamespace

from protego import Protego

from app.research.consolidate import _clean_points, numbers
from app.research.documents import clean_url, url_key
from app.research.extract import _page_of, normalise_rating, proven
from app.research.sources import _lower_rules, broker_for_url

TEXT = "[page 1]\nLandmark Cars Ltd\nCMP: INR 476\nRating: BUY\nTarget Price: INR 1,23,456\n\n[page 2]\nRisks: demand slowdown"


def test_quote_must_be_in_text_with_the_number():
    assert proven(TEXT, "Target Price: INR 1,23,456", 123456)
    assert proven(TEXT, "CMP: INR 476", 476)
    assert not proven(TEXT, "Target Price: INR 600", 600)        # invented quote
    assert not proven(TEXT, "Target Price: INR 1,23,456", 999)   # number not in quote
    assert not proven(TEXT, "x", None)                           # too short to prove anything


def test_page_of_quote():
    assert _page_of(TEXT, "Rating: BUY") == 1
    assert _page_of(TEXT, "demand slowdown") == 2


def test_rating_words():
    assert normalise_rating("Accumulate") == "buy"
    assert normalise_rating("Overweight") == "buy"
    assert normalise_rating("Underweight") == "sell"
    assert normalise_rating("REDUCE") == "sell"
    assert normalise_rating("Neutral") == "hold"
    assert normalise_rating("among its top picks") == ""


def _call(rating, target, call_type="research"):
    return SimpleNamespace(rating=rating, target_price=target, currency="INR", call_type=call_type)


def test_target_stats_ignore_technical_trades():
    stats = numbers([_call("buy", 600), _call("hold", 500), _call("buy", 200, "technical")])
    assert stats["counts"] == {"buy": 1, "hold": 1, "sell": 0, "unrated": 0}
    assert stats["avg_target"] == 550 and stats["high_target"] == 600 and stats["low_target"] == 500
    assert stats["technical_calls"] == 1


def test_strict_robots_reading_honours_case():
    rules = "User-agent: *\nDisallow: /MailContent/\n"
    url = "https://x.example/mailcontent/report.pdf"
    assert Protego.parse(rules).can_fetch(url, "ArihantDesk")          # the standard allows it
    assert not Protego.parse(_lower_rules(rules)).can_fetch(url, "ArihantDesk")  # we don't


def test_only_approved_domains():
    assert broker_for_url("https://research.hdfcsec.com/a.pdf")["key"] == "hdfcsec"
    assert broker_for_url("https://evil-hdfcsec.com/a.pdf") is None
    assert broker_for_url("https://www.plindia.com/a.pdf") is None  # not on the user's list
    assert broker_for_url("https://example.com/a.pdf") is None


def test_duplicate_links_share_a_key():
    a = "https://WWW.Broker.com/r/report.pdf?utm_source=x&t=123#page=2"
    b = "https://www.broker.com/r/report.pdf"
    assert clean_url(a) == b and url_key(a) == url_key(b)


def test_consolidated_points_need_real_citations():
    points = _clean_points([
        {"text": "Margins improving", "calls": [1, 2, 99]},
        {"text": "Invented", "calls": [42]},
        {"text": "", "calls": [1]},
    ], {1, 2, 3})
    assert points == [{"text": "Margins improving", "calls": [1, 2]}]


# --------------------------------------------------------------------------- #
# Read + consolidate against a real (in-memory) database with a fake AI
# --------------------------------------------------------------------------- #
from datetime import datetime  # noqa: E402

import pytest  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.db import Base  # noqa: E402
from app.models import Ticker  # noqa: E402
from app.research import consolidate, extract  # noqa: E402
from app.research import models as rm  # noqa: E402


@pytest.fixture()
def db(monkeypatch):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Ticker(symbol="TATASTEEL", exchange="NSE", company_name="Tata Steel", market="INDIA", aliases=[]))
    session.commit()
    monkeypatch.setattr(extract, "resolve_equity", lambda *a, **k: None)
    yield session
    session.close()


PDF_TEXT = (
    "[page 1]\nTata Steel (TATA IN)\nRating: Accumulate | CMP: INR 163 | TP: INR 186\n"
    "We maintain 'Accumulate' with a revised TP of INR186 (INR190 earlier)."
)


def _report(db, broker, text=PDF_TEXT, kind="pdf"):
    report = rm.ResearchReport(kind=kind, broker=broker, title="Tata Steel", source_url=f"https://x/{broker}",
                               url_key=broker * 4, text=text, status="downloaded",
                               published_at=datetime.utcnow())
    db.add(report)
    db.commit()
    return report


def test_read_keeps_only_proven_numbers(db, monkeypatch):
    monkeypatch.setattr(extract, "complete_json", lambda *a, **k: {
        "report_type": "company", "calls": [
            {"company": "Tata Steel", "nse_symbol": "TATASTEEL", "rating": "Accumulate",
             "rating_quote": "We maintain 'Accumulate'", "target_price": 186,
             "target_quote": "revised TP of INR186", "prior_target": 190,
             "price_in_report": 999, "price_quote": "CMP: INR 999",          # invented
             "summary": ["a", "b", "c"], "outlook": "up", "call_type": "research"},
            {"company": "Imaginary Corp", "rating": "Buy", "rating_quote": "Buy it"},  # not in text
        ]})
    report = _report(db, "HDFC Securities")
    assert extract.read_report(db, report) == 1
    call = report.calls[0]
    assert (call.symbol, call.rating, call.target_price, call.prior_target) == ("TATASTEEL", "buy", 186, 190)
    assert call.price_in_report is None                      # invented price dropped
    assert [e["field"] for e in call.evidence] == ["rating", "target_price"]
    assert report.status == "read"


def test_news_call_without_broker_is_dropped(db, monkeypatch):
    monkeypatch.setattr(extract, "complete_json", lambda *a, **k: {"broker": "", "calls": [
        {"company": "Tata Steel", "rating": "Accumulate", "rating_quote": "We maintain 'Accumulate'"}]})
    report = _report(db, "", kind="news")
    assert extract.read_report(db, report) == 0 and report.status == "no_calls"


def test_consolidated_view_cites_real_calls(db, monkeypatch):
    def fake(system, user, **_):
        if "compare several" in system:
            return {"outlook": "up", "consensus": "agree", "summary": "Both positive.",
                    "positives": [{"text": "Deal is cheaper", "calls": [1, 2, 77]}], "negatives": []}
        return {"calls": [{"company": "Tata Steel", "nse_symbol": "TATASTEEL", "rating": "Accumulate",
                           "rating_quote": "We maintain 'Accumulate'", "target_price": 186,
                           "target_quote": "revised TP of INR186", "outlook": "up"}]}
    monkeypatch.setattr(extract, "complete_json", fake)
    monkeypatch.setattr(consolidate, "complete_json", fake)
    for broker in ("HDFC Securities", "Axis Securities"):
        extract.read_report(db, _report(db, broker))
    db.commit()
    view = consolidate.build_view(db, "TATASTEEL")
    assert view.outlook == "up" and view.positives == [{"text": "Deal is cheaper", "calls": [1, 2]}]
    assert consolidate.build_view(db, "TATASTEEL").id == view.id   # unchanged calls: no new AI call
    stats = consolidate.numbers(consolidate.active_calls(db, "TATASTEEL"))
    assert stats["avg_target"] == 186 and stats["counts"]["buy"] == 2


def _read_call(db, broker, rating, target, prior=None, call_type="research", kind="pdf"):
    report = rm.ResearchReport(kind=kind, broker=broker, title="t", source_url=f"https://x/{broker}{target}",
                               url_key=f"{broker}{target}{call_type}", status="read",
                               published_at=datetime.utcnow())
    db.add(report)
    db.flush()
    call = rm.ResearchCall(report_id=report.id, company_name="Tata Steel", symbol="TATASTEEL", exchange="NSE",
                           rating_raw=rating.title(), rating=rating, target_price=target, prior_target=prior,
                           currency="INR", call_type=call_type, summary=["Volumes up."])
    db.add(call)
    db.commit()
    return call


def test_recent_calls_feed_home_and_morning(db, monkeypatch):
    from app import morning
    from app.research.recent import call_text, recent_calls, target_move

    old = _read_call(db, "Motilal Oswal", "buy", 180.0)
    old.report.published_at = datetime(2020, 1, 1)
    newer = _read_call(db, "Motilal Oswal", "buy", 186.0, prior=190.0)
    _read_call(db, "Axis Securities", "sell", 140.0, kind="news")
    _read_call(db, "Axis Securities", "buy", 175.0, call_type="technical")  # trade, not research
    db.commit()

    calls = recent_calls(db)
    assert {c.report.broker for c in calls} == {"Motilal Oswal", "Axis Securities"}
    assert newer in calls and old not in calls
    assert target_move(newer) == "cuts target"
    assert call_text(newer) == "Motilal Oswal: Buy Tata Steel, target ₹186 (was ₹190)"

    seen = {}

    def fake_ai(system, user, max_tokens):
        seen["payload"] = user
        return {"items": [{"symbol": "NSE:TATASTEEL", "direction": "up", "impact": "medium",
                           "summary": "Two brokers back Tata Steel. One trimmed its target slightly.",
                           "key_points": ["• Motilal Oswal: Buy, target cut to ₹186", "", "Only two brokers"],
                           "evidence": [f"b{newer.id}"]}]}

    monkeypatch.setattr(morning, "ai_available", lambda: True)
    monkeypatch.setattr(morning, "complete_json", fake_ai)
    result = morning.build_morning_list(db, "INDIA")
    assert result["items"] == 1
    assert "Motilal Oswal: Buy Tata Steel" in seen["payload"]
    item = db.execute(__import__("sqlalchemy").select(morning.MorningItem)).scalars().one()
    assert item.brokerage_count == 2
    assert any("target ₹186" in r["text"] for r in item.reasons)
    # The overview first, then its key points (cleaned), then the sources.
    assert item.reasons[0] == {"text": "Two brokers back Tata Steel. One trimmed its target slightly.",
                               "kind": "ai", "url": ""}
    assert [r["text"] for r in item.reasons if r["kind"] == "ai_point"] == [
        "Motilal Oswal: Buy, target cut to ₹186", "Only two brokers"]
