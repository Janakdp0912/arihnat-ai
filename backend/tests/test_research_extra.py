"""Long reports, scanned PDFs, broker listing pages, track record, model tiers."""

from datetime import date, datetime

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.db import Base
from app.research import documents, track
from app.research import models as rm


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


# --------------------------------------------------------------------------- #
# Long reports: later pages kept only when they hold a call
# --------------------------------------------------------------------------- #
def test_long_report_keeps_call_pages_with_real_numbers():
    pages = [f"intro {i}" for i in range(1, 7)]  # pages 1-6 always kept
    pages += ["macro chart we add and hold views", "Tata Steel: BUY, TP Rs 186", "appendix"]
    text, kept = documents.select_pages(pages)
    assert kept == 7
    assert "[page 8]\nTata Steel: BUY, TP Rs 186" in text
    assert "[page 7]" not in text and "[page 9]" not in text


def test_long_report_respects_the_text_cap(monkeypatch):
    monkeypatch.setattr(documents, "MAX_TEXT_CHARS", 50)
    text, kept = documents.select_pages(["x" * 30, "y" * 30])
    assert kept == 1 and "y" not in text


# --------------------------------------------------------------------------- #
# Broker listing pages
# --------------------------------------------------------------------------- #
LISTING_HTML = """
<a href="/ResReport/TATA-2-12-26-PL.pdf">Tata Steel - Q2 update</a>
<a href="https://simplehai.axisdirect.in/ResReport/Banks-2-12-26-PL.pdf"><span>Banks</span></a>
<a href="/pdf/Investor-Charter.pdf">Investor charter</a>
<a href="https://evil.example/ResReport/x.pdf">elsewhere</a>
"""


def test_listing_queues_only_research_pdfs_on_the_broker_site(db, monkeypatch):
    monkeypatch.setattr(documents, "LISTINGS", [{"broker": "axis", "url": "https://simplehai.axisdirect.in/",
                                                 "pdf": r"/ResReport/"}])
    monkeypatch.setattr(documents, "fetch_public",
                        lambda *a, **k: (LISTING_HTML.encode(), "https://simplehai.axisdirect.in/", "text/html"))
    stats = documents.discover_listings(db, max_new=10)
    assert stats["queued"] == 2
    rows = db.execute(select(rm.ResearchReport)).scalars().all()
    assert {r.title for r in rows} == {"Tata Steel - Q2 update", "Banks-2-12-26-PL"}  # short link text: file name
    assert all(r.discovered_via == "listing" and r.broker == "Axis Securities" for r in rows)
    assert documents.discover_listings(db, max_new=10)["skipped_known"] == 2  # no duplicates


# --------------------------------------------------------------------------- #
# Scanned PDFs
# --------------------------------------------------------------------------- #
def _scanned(db, tmp_path, monkeypatch):
    monkeypatch.setattr(documents, "DATA_DIR", tmp_path)
    (tmp_path / "s.pdf").write_bytes(b"%PDF-1.4")
    report = rm.ResearchReport(kind="pdf", broker="SMIFS", title="t", source_url="https://smifs.com/a.pdf",
                               url_key="k", status="scanned", file_path="s.pdf")
    db.add(report)
    db.commit()
    return report


def test_scanned_pdf_is_transcribed_page_by_page(db, tmp_path, monkeypatch):
    report = _scanned(db, tmp_path, monkeypatch)
    monkeypatch.setattr(documents, "_render_pages", lambda path, pages: [b"png1", b"png2"])
    seen = []

    def fake_ai(system, user, max_tokens, images=None, timeout=60, tier="fast"):
        seen.append(images)
        return {"text": "Glenmark Pharma Rating BUY Target Rs 1,900 " * 5}

    monkeypatch.setattr("app.llm.complete_json", fake_ai)
    documents.ocr_report(report)
    assert report.status == "downloaded" and report.text_source == "ocr"
    assert report.text.startswith("[page 1]\n") and "[page 2]" in report.text
    assert seen == [[b"png1"], [b"png2"]]
    assert "transcribed by AI" in report.status_note


def test_scanned_pdf_ai_failure_retries_then_fails(db, tmp_path, monkeypatch):
    report = _scanned(db, tmp_path, monkeypatch)
    monkeypatch.setattr(documents, "_render_pages", lambda path, pages: [b"png1"])
    monkeypatch.setattr("app.llm.complete_json", lambda *a, **k: None)
    for _ in range(3):
        documents.ocr_report(report)
    assert report.status == "failed"


# --------------------------------------------------------------------------- #
# Track record (pure rules)
# --------------------------------------------------------------------------- #
DATES = ["2026-01-01", "2026-01-02", "2026-01-05", "2026-02-01", "2026-03-01"]


def test_target_hit_uses_closes_after_the_report():
    out = track.evaluate(110.0, None, "2026-01-01", 100.0, DATES, [999, 101, 105, 111, 108], date(2026, 3, 2))
    assert out["status"] == "hit" and out["hit_date"] == "2026-02-01" and out["days_to_hit"] == 31
    assert out["direction"] == "up" and out["base_source"] == "report"


def test_down_call_and_base_from_first_close():
    out = track.evaluate(90.0, None, "2026-01-01", None, DATES, [100, 100, 95, 97, 96], date(2026, 3, 2))
    assert out["status"] == "open" and out["direction"] == "down" and out["base_price"] == 100
    assert out["best_pct"] == pytest.approx(5.0)  # best move in the call's direction


def test_target_missed_after_the_horizon():
    out = track.evaluate(200.0, None, "2026-01-01", 100.0, DATES, [100, 101, 102, 103, 104], date(2027, 1, 2))
    assert out["status"] == "missed"


def test_scorecard_waits_for_enough_resolved_calls(db):
    def outcome(cid, broker, status, ret=None, direction="up"):
        db.add(rm.ResearchCallOutcome(call_id=cid, broker=broker, symbol="X", target=1.0, status=status,
                                      return_pct=ret, direction=direction, checked_at=datetime.utcnow()))
    for i in range(5):
        outcome(i + 1, "A", "hit" if i < 4 else "missed")
    outcome(10, "B", "hit")
    outcome(11, "B", "open", ret=-4.0, direction="down")
    db.commit()
    card = {b["broker"]: b for b in track.scorecard(db)["brokers"]}
    assert card["A"]["hit_rate"] == 80.0
    assert card["B"]["hit_rate"] is None  # too early: one resolved call
    assert card["B"]["open_avg_move_pct"] == 4.0  # a down call whose stock fell is going its way


# --------------------------------------------------------------------------- #
# Model tiers
# --------------------------------------------------------------------------- #
def test_analysis_tier_prefers_the_strong_model(monkeypatch):
    from app import llm

    class FakeRuntime:
        @staticmethod
        def claude_available():
            return True

        @staticmethod
        def claude_model(name):
            return "anthropic:claude-haiku-5-5"

        @staticmethod
        def build_model_chain(primary, fallback, default_primary, default_fallback):
            first = next(p for p in primary if p)
            backup = next(f for f in fallback if f)
            return [first, backup]

    monkeypatch.setattr(llm, "_runtime", lambda: FakeRuntime)
    monkeypatch.delenv("AI_ANALYSIS_MODEL", raising=False)
    assert llm.analysis_chain() == ["anthropic:claude-opus-5-5", "anthropic:claude-haiku-5-5"]
    monkeypatch.setenv("AI_ANALYSIS_MODEL", "anthropic:claude-sonnet-5-5")
    assert llm.analysis_chain()[0] == "anthropic:claude-sonnet-5-5"


def test_buy_with_target_below_price_is_not_tracked():
    out = track.evaluate(90.0, None, "2026-01-01", 100.0, DATES, [100] * 5, date(2026, 3, 2), rating="buy")
    assert out["status"] == "no_data"


def test_generic_link_text_falls_back_to_file_name():
    assert documents._listing_title("Read Report", "https://plindia.com/ResReport/AXSB-1-12-26-PL.pdf") == "AXSB-1-12-26-PL"
    assert documents._listing_title(
        "", "https://calltracking.ventura1.com/TechnicalCalls/quaterly/639305270270946643_Eicher%20Motors%20Q2%20FY27.pdf",
    ) == "Eicher Motors Q2 FY27"
    assert documents._listing_title("Tata Steel - Q2 update", "https://x/a.pdf") == "Tata Steel - Q2 update"


# --------------------------------------------------------------------------- #
# New Buys / Downgrades to Sell
# --------------------------------------------------------------------------- #
from app.research import changes, extract  # noqa: E402


def test_stated_action_needs_a_real_quote():
    text = "We upgrade Tata Steel to BUY from HOLD with a TP of Rs 186."
    good = {"rating_action": "upgrade", "prior_rating": "HOLD", "action_quote": "upgrade Tata Steel to BUY from HOLD"}
    assert extract.proven_action(text, good) == ("upgrade", "HOLD", "upgrade Tata Steel to BUY from HOLD")
    invented = {"rating_action": "upgrade", "prior_rating": "SELL", "action_quote": "upgrade to BUY from SELL"}
    assert extract.proven_action(text, invented) == ("", "", "")
    wrong_word = {"rating_action": "downgrade", "action_quote": "upgrade Tata Steel to BUY from HOLD"}
    assert extract.proven_action(text, wrong_word) == ("", "", "")


def _call(db, broker, rating_raw, day, symbol="TATASTEEL", action="", prior="", kind="pdf"):
    report = rm.ResearchReport(kind=kind, broker=broker, title="t", source_url=f"https://x/{broker}{day}{symbol}",
                               url_key=f"{broker}{day}{symbol}", status="read",
                               published_at=datetime.utcnow().replace(day=1) if day == 0 else datetime.utcnow())
    db.add(report)
    db.flush()
    call = rm.ResearchCall(report_id=report.id, company_name="Tata Steel", symbol=symbol, exchange="NSE",
                           rating_raw=rating_raw, rating=extract.normalise_rating(rating_raw), target_price=180.0,
                           call_type="research", summary=["Call.", "Volumes up.", "Risk."],
                           rating_action=action, prior_rating_raw=prior, action_source="report" if action else "")
    db.add(call)
    db.commit()
    return call


def test_history_turns_hold_then_buy_into_a_new_buy(db):
    old = _call(db, "Motilal Oswal", "Neutral", 0)
    old.report.published_at = datetime(2026, 6, 1)
    new = _call(db, "Motilal Oswal", "Buy", 1)
    _call(db, "Axis Securities", "Buy", 1)  # first call seen from this broker: change not known
    db.commit()
    assert changes.infer_from_history(db) == 1
    assert (new.rating_action, new.prior_rating_raw, new.action_source) == ("upgrade", "Neutral", "history")
    lists = changes.rating_changes(db, days=7)
    assert [r["broker"] for r in lists["new_buys"]] == ["Motilal Oswal"]
    assert lists["new_buys"][0]["change"] == "upgraded to Buy from Neutral"


def test_stated_changes_sort_into_the_right_lists(db):
    _call(db, "HDFC Securities", "SELL", 1, symbol="A", action="downgrade", prior="ADD")
    _call(db, "Goldman Sachs", "Buy", 1, symbol="B", action="initiate", kind="news")
    _call(db, "Jefferies", "HOLD", 1, symbol="C", action="downgrade", prior="BUY")
    _call(db, "Kotak", "Buy", 1, symbol="D", action="maintain")
    lists = changes.rating_changes(db, days=7)
    assert [r["symbol"] for r in lists["downgrades_to_sell"]] == ["A"]
    assert [r["symbol"] for r in lists["new_buys"]] == ["B"]
    assert [r["symbol"] for r in lists["other_changes"]] == ["C"]  # Buy -> Hold: a cut, not to Sell


def test_rereading_a_report_keeps_call_ids(db, monkeypatch):
    report = rm.ResearchReport(kind="pdf", broker="Motilal Oswal", title="t", source_url="https://x/r", url_key="r",
                               status="downloaded", text="Tata Steel Rating: BUY TP: Rs 186 We upgrade to BUY from HOLD")
    db.add(report)
    db.commit()
    monkeypatch.setattr(extract, "resolve_stock", lambda db, c, s: ("TATASTEEL", "NSE", "Tata Steel"))

    def answer(rating_action):
        return {"broker": "", "calls": [{
            "company": "Tata Steel", "rating": "BUY", "rating_quote": "Rating: BUY", "target_price": 186,
            "target_quote": "TP: Rs 186", "summary": ["a", "b", "c"], "rating_action": rating_action,
            "prior_rating": "HOLD", "action_quote": "upgrade to BUY from HOLD"}]}

    monkeypatch.setattr(extract, "complete_json", lambda *a, **k: answer(""))
    extract.read_report(db, report)
    db.commit()
    first_id = report.calls[0].id
    monkeypatch.setattr(extract, "complete_json", lambda *a, **k: answer("upgrade"))
    extract.read_report(db, report)
    db.commit()
    assert report.calls[0].id == first_id
    assert report.calls[0].rating_action == "upgrade" and report.calls[0].prior_rating_raw == "HOLD"


def test_reread_keeps_a_proven_call_the_ai_missed(db, monkeypatch):
    text = "Tata Steel Rating: BUY TP: Rs 186. Infosys Rating: SELL TP: Rs 1,200"
    report = rm.ResearchReport(kind="pdf", broker="Motilal Oswal", title="t", source_url="https://x/k", url_key="k",
                               status="downloaded", text=text)
    db.add(report)
    db.commit()
    monkeypatch.setattr(extract, "resolve_stock", lambda db, c, s: (c.split()[0].upper(), "NSE", c))

    def call(company, rating, tp):
        return {"company": company, "rating": rating, "rating_quote": f"{company} Rating: {rating}",
                "target_price": tp, "target_quote": f"TP: Rs {tp:,}", "summary": ["a", "b", "c"]}

    monkeypatch.setattr(extract, "complete_json", lambda *a, **k: {"broker": "", "calls": [
        call("Tata Steel", "BUY", 186), call("Infosys", "SELL", 1200)]})
    extract.read_report(db, report)
    db.commit()
    monkeypatch.setattr(extract, "complete_json", lambda *a, **k: {"broker": "", "calls": [call("Tata Steel", "BUY", 186)]})
    extract.read_report(db, report)
    db.commit()
    assert sorted(c.company_name for c in report.calls) == ["Infosys", "Tata Steel"]


def test_reread_does_not_erase_a_proven_target(db, monkeypatch):
    text = "Tata Steel Rating: BUY TP: Rs 186"
    report = rm.ResearchReport(kind="pdf", broker="Motilal Oswal", title="t", source_url="https://x/z", url_key="z",
                               status="downloaded", text=text)
    db.add(report)
    db.commit()
    monkeypatch.setattr(extract, "resolve_stock", lambda db, c, s: ("TATASTEEL", "NSE", c))
    full = {"company": "Tata Steel", "rating": "BUY", "rating_quote": "Tata Steel Rating: BUY",
            "target_price": 186, "target_quote": "TP: Rs 186", "summary": ["a", "b", "c"]}
    monkeypatch.setattr(extract, "complete_json", lambda *a, **k: {"broker": "", "calls": [full]})
    extract.read_report(db, report)
    db.commit()
    no_target = {**full, "target_price": None, "target_quote": ""}
    monkeypatch.setattr(extract, "complete_json", lambda *a, **k: {"broker": "", "calls": [no_target]})
    extract.read_report(db, report)
    db.commit()
    call = report.calls[0]
    assert call.target_price == 186.0
    assert {e["field"] for e in call.evidence} == {"rating", "target_price"}


def test_brokers_short_names_find_their_stock():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.db import Base
    from app.models import Ticker

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        for symbol, name, aliases in (("HAL", "Hindustan Aeronautics", ["hal"]),
                                      ("MEDANTA", "Global Health Limited", []),
                                      ("LT", "Larsen & Toubro", ["l&t"])):
            session.add(Ticker(symbol=symbol, exchange="NSE", company_name=name, market="INDIA", aliases=aliases))
        session.commit()
        assert extract.resolve_stock(session, "HAL", "")[0] == "HAL"
        assert extract.resolve_stock(session, "Global Health Ltd (Medanta)", "")[0] == "MEDANTA"
        assert extract.resolve_stock(session, "Larsen and Toubro", "")[0] == "LT"
