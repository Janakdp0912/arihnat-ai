"""Read the document behind an NSE or BSE filing.

The exchange feeds give a one-line subject. What happened (order value, results,
who resigned and why) is in the attached PDF or XML, so it is read and given to
the AI with the headline. Only the exchanges' own file servers are read, with
the same robots.txt, public-address and size checks as research PDFs.

The text is kept apart from the story body: cover letters name "BSE Limited"
and other firms, which must not turn up in searches or stock filters.
"""

from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed, TimeoutError as FutureTimeout
from datetime import datetime, timedelta
from urllib.parse import urlsplit

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .logging_setup import logged
from .models import NewsItem
from .research.documents import _pdf_text, _poppler_text
from .research.sources import FetchRefused, fetch_public

log = logging.getLogger(__name__)

HOSTS = ("nsearchives.nseindia.com", "nsearchives.nseindia.in", "www.bseindia.com")
MAX_BYTES = 15_000_000
MAX_CHARS = 9000
MIN_CHARS = 200  # less than this from a PDF means a scanned image
WORKERS = 4
MAX_ATTEMPT_AGE = timedelta(hours=48)


def is_filing(item: NewsItem) -> bool:
    """An exchange story whose link is a document we can read."""
    if not (item.source_key or "").startswith(("nse_", "bse_")):
        return False
    parts = urlsplit(item.url or "")
    return parts.hostname in HOSTS and parts.path.lower().endswith((".pdf", ".xml"))


def source_text(item: NewsItem) -> str:
    """Everything known about a story: the feed's words, then the filing's."""
    body = (item.body or "").strip()
    filing = (item.filing_text or "").strip()
    return f"{body}\n\nFiling document:\n{filing}" if filing else body


def _trim_letterhead(text: str) -> str:
    """Start at the letter's subject line: before it are addresses."""
    text = " ".join(text.replace("[page 1]", " ").split())
    subject = re.search(r"\bSub(?:ject)?\s*[:\-–.]", text[:3000], re.I)
    return text[subject.start():] if subject else text


def _xml_text(data: bytes) -> str:
    """'FieldName: value' lines from an XBRL filing."""
    if b"<!DOCTYPE" in data[:2000] or b"<!ENTITY" in data:
        return ""
    lines = []
    for node in ET.fromstring(data).iter():
        tag = node.tag.rsplit("}", 1)[-1]
        namespace = node.tag.partition("}")[0]
        value = " ".join((node.text or "").split())
        if value and not len(node) and "xbrl.org" not in namespace:
            lines.append(f"{re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', tag)}: {value}")
    return "\n".join(lines)


def read_filing(url: str) -> tuple[str, str]:
    """(status, text). status: ok | scanned | blocked | failed."""
    try:
        data, _, _ = fetch_public(
            url, MAX_BYTES, brokers_only=False, accept="application/pdf,application/xml,*/*;q=0.5",
        )
        if data.startswith(b"%PDF"):
            try:
                text = _pdf_text(data)[0]
            except Exception:  # noqa: BLE001 - try the other extractor
                text = ""
            if len(text) < MIN_CHARS:
                text = (_poppler_text(data) or ("",))[0]
            if len(text) < MIN_CHARS:
                return "scanned", ""
            text = _trim_letterhead(text)
        elif data.lstrip().startswith(b"<?xml"):
            text = _xml_text(data)
        else:
            return "failed", ""
    except FetchRefused as exc:
        log.info("Filing not read: %s", exc)
        return "blocked", ""
    except Exception as exc:  # noqa: BLE001 - a bad file must not stop the others
        log.info("Filing not read: %s", type(exc).__name__)
        return "failed", ""
    return ("ok", text[:MAX_CHARS]) if text else ("failed", "")


def _store(db: Session, item: NewsItem, status: str, text: str) -> None:
    item.article_checked_at = datetime.utcnow()
    # What the story page says the summary was written from.
    item.article_status = {"ok": "filing", "scanned": "scanned"}.get(status, "filing_fail")
    item.article_url = (item.url or "")[:2000]
    if text:
        item.filing_text = text
        item.ai_checked_at = None  # label (and summarise) again from the document
        item.ai_attempts = 0
    db.commit()


@logged(quiet_when_idle=True)
def read_filings(db: Session, items: list[NewsItem], budget: float = 25.0) -> dict:
    """Read the unread filings among ``items``; give up waiting after ``budget`` seconds.

    What is not read in time stays unread and is picked up by the next job.
    """
    wanted = {i.id: i for i in items if i.article_checked_at is None and is_filing(i)}
    if not wanted:
        return {"ok": 0}
    stats: dict[str, int] = {"ok": 0}
    pool = ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="filing")
    futures = {pool.submit(read_filing, item.url): item for item in wanted.values()}
    try:
        for future in as_completed(futures, timeout=budget):
            status, text = future.result()
            _store(db, futures[future], status, text)
            stats[status] = stats.get(status, 0) + 1
    except FutureTimeout:
        stats["left_for_later"] = sum(1 for f in futures if not f.done())
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return stats


def unread(db: Session, limit: int) -> list[NewsItem]:
    """Newest filings not yet read."""
    effective = func.coalesce(NewsItem.published_at, NewsItem.fetched_at)
    rows = db.execute(
        select(NewsItem).where(
            NewsItem.article_checked_at.is_(None), NewsItem.is_demo.is_(False),
            effective >= datetime.utcnow() - MAX_ATTEMPT_AGE,
            or_(NewsItem.url.ilike("%.pdf"), NewsItem.url.ilike("%.xml")),
            or_(NewsItem.source_key.like("nse%"), NewsItem.source_key.like("bse%")),
        ).order_by(effective.desc()).limit(limit)
    ).scalars().all()
    return [row for row in rows if is_filing(row)]


def filing_job(limit: int = 30) -> dict:
    """Scheduler entry point: catch up on filings not read as they arrived."""
    from .db import SessionLocal

    db = SessionLocal()
    try:
        return read_filings(db, unread(db, limit), budget=50)
    except Exception:  # noqa: BLE001 - never kill the scheduler
        db.rollback()
        log.exception("Filing reading job failed")
        return {"error": True}
    finally:
        db.close()


def read_filings_by_id(ids: list[int], budget: float = 25.0) -> None:
    """For a background thread: read these stories' filings in a session of its own."""
    from .db import SessionLocal

    db = SessionLocal()
    try:
        rows = db.execute(select(NewsItem).where(NewsItem.id.in_(ids))).scalars().all()
        read_filings(db, list(rows), budget)
    except Exception:  # noqa: BLE001 - labelling must still happen
        db.rollback()
        log.exception("Reading new filings failed")
    finally:
        db.close()
