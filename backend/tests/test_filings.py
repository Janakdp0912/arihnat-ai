"""Exchange filings are read, and their text reaches the AI but not the filters."""

from datetime import datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app import filings
from app.db import Base
from app.models import NewsItem


def item(n=1, url="https://nsearchives.nseindia.com/corporate/A_1.pdf", key="nse_announcements"):
    return NewsItem(
        title=f"Acme Limited: order {n}", url=url, body="Acme has informed the Exchange.",
        source_key=key, source_name="NSE announcements", market="INDIA", content_hash=str(n),
        published_at=datetime.utcnow(), ai_checked_at=datetime.utcnow(),
    )


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def test_only_exchange_documents_are_read():
    assert filings.is_filing(item())
    assert filings.is_filing(item(url="https://www.bseindia.com/x/y.pdf", key="bse_announcements"))
    assert not filings.is_filing(item(url="https://evil.example/a.pdf"))
    assert not filings.is_filing(item(url="https://www.nseindia.com/companies-listing#abc"))
    assert not filings.is_filing(item(key="livemint"))


def test_document_text_is_stored_apart_and_relabelled(db, monkeypatch):
    row = item()
    db.add(row)
    db.commit()
    monkeypatch.setattr(filings, "read_filing", lambda url: ("ok", "Sub: order worth Rs 120 crore from BSE Limited"))
    assert filings.read_filings(db, filings.unread(db, 10))["ok"] == 1
    assert row.body == "Acme has informed the Exchange."  # searches and filters see only this
    assert "Rs 120 crore" in filings.source_text(row)
    assert row.ai_checked_at is None and row.article_status == "filing"
    assert filings.unread(db, 10) == []


def test_unreadable_document_keeps_the_label_and_is_not_retried(db, monkeypatch):
    row = item()
    db.add(row)
    db.commit()
    monkeypatch.setattr(filings, "read_filing", lambda url: ("scanned", ""))
    filings.read_filings(db, [row])
    assert row.article_status == "scanned" and row.ai_checked_at is not None
    assert filings.unread(db, 10) == []


def test_xml_filing_becomes_named_lines():
    xml = b'<?xml version="1.0"?><a xmlns:x="http://www.sebi.gov.in/x"><x:DateOfMeeting>30-01-2027</x:DateOfMeeting></a>'
    assert filings._xml_text(xml) == "Date Of Meeting: 30-01-2027"
    assert filings._xml_text(b'<?xml version="1.0"?><!DOCTYPE a [<!ENTITY b "c">]><a>&b;</a>') == ""
