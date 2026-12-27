"""Find the publisher's own copy of a news story and read its text.

Our feeds give Google News links, which cannot be read (Google's robots.txt
disallows /rss/articles/ and the links do not contain the publisher URL). So:

1. search the exact headline (shared, rate-limited Firecrawl client);
2. pick the result that is clearly the same story, preferring the publisher's
   own site and skipping social media and aggregators;
3. read that page ourselves, only if its robots.txt allows it, with the same
   public-address and size checks as research PDFs;
4. if the page is blocked or paywalled, keep the search engine's snippet,
   which is still more than the headline.

Only stories that matter are read (opened by the user, or AI-rated high or
medium impact), within a daily cap, because each search costs a credit.
"""

from __future__ import annotations

import logging
import re
import threading
from datetime import datetime, timedelta
from difflib import SequenceMatcher
from urllib.parse import urlsplit

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .filings import is_filing, read_filings
from .logging_setup import logged
from .firecrawl_client import available as search_available
from .firecrawl_client import search as firecrawl_search
from .models import NewsItem, NewsSignal, NewsView
from .sources import exchanges_only
from .report_content import _extract_text
from .research.sources import FetchRefused, fetch_public

log = logging.getLogger(__name__)

DAILY_LIMIT = 150
PER_PASS = 8
MIN_TITLE_MATCH = 0.72
MAX_PAGE_BYTES = 2_000_000
MAX_TEXT_CHARS = 6000
SKIP_HOSTS = (
    "news.google.com", "x.com", "twitter.com", "linkedin.com", "facebook.com", "youtube.com",
    "instagram.com", "reddit.com", "msn.com", "marketwatch.com", "threads.net", "threads.com", "t.me",
)


def clean_title(title: str) -> str:
    """Drop the " - Publisher" suffix Google News adds."""
    return re.sub(r"\s+[-|–]\s+[^-|–]{2,60}$", "", (title or "").strip()).strip()


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def _publisher_key(name: str) -> str:
    return re.sub(r"[^a-z]", "", (name or "").casefold())[:6]


def pick_result(title: str, publisher: str, rows: list[dict]) -> tuple[dict | None, float]:
    """The result that is the same story, preferring the publisher's own site."""
    wanted = clean_title(title).casefold()
    key = _publisher_key(publisher)
    best, best_score, best_sim = None, 0.0, 0.0
    for row in rows:
        url = str(row.get("url") or "")
        host = _host(url)
        if not url.startswith("http") or any(host == h or host.endswith("." + h) for h in SKIP_HOSTS):
            continue
        sim = SequenceMatcher(None, wanted, clean_title(str(row.get("title") or "")).casefold()).ratio()
        on_publisher = bool(key) and key in re.sub(r"[^a-z]", "", host)
        score = sim + (0.25 if on_publisher else 0.0)
        if score > best_score:
            best, best_score, best_sim = row, score, sim
    if best is None or best_sim < MIN_TITLE_MATCH:
        return None, best_sim
    return best, best_sim


@logged()
def read_article(title: str, publisher: str) -> dict:
    """{status, url, text}. status: ok | snippet | blocked | not_found | failed | no_search."""
    if not search_available():
        return {"status": "no_search", "url": "", "text": ""}
    rows = firecrawl_search(clean_title(title), limit=6, tbs="qdr:w")
    if rows is None:
        return {"status": "failed", "url": "", "text": ""}
    row, _ = pick_result(title, publisher, rows)
    if not row:
        return {"status": "not_found", "url": "", "text": ""}
    url = str(row["url"])
    snippet = str(row.get("description") or "").strip()
    try:
        data, final_url, content_type = fetch_public(
            url, MAX_PAGE_BYTES, brokers_only=False, accept="text/html,application/xhtml+xml",
        )
        text = _extract_text(data.decode("utf-8", errors="replace")) if "html" in content_type else ""
    except FetchRefused as exc:
        log.info("Article not read (%s): %s", _host(url), exc)
        return {"status": "blocked" if snippet else "failed", "url": url, "text": snippet, "note": str(exc)}
    except Exception as exc:  # noqa: BLE001 - network trouble must not stop labelling
        log.info("Article fetch failed (%s): %s", _host(url), type(exc).__name__)
        return {"status": "snippet" if snippet else "failed", "url": url, "text": snippet}
    if len(text) >= 400:
        return {"status": "ok", "url": final_url, "text": text[:MAX_TEXT_CHARS]}
    return {"status": "snippet" if snippet else "failed", "url": final_url, "text": snippet}


def _remaining_today(db: Session) -> int:
    used = db.scalar(
        select(func.count()).select_from(NewsItem)
        .where(NewsItem.article_checked_at >= datetime.utcnow() - timedelta(days=1),
               NewsItem.filing_text.is_(None) | (NewsItem.filing_text == ""))
    ) or 0
    return max(0, DAILY_LIMIT - used)


def candidates(db: Session, limit: int) -> list[NewsItem]:
    """Unread stories worth a search: opened by the user first, then high/medium impact."""
    since = datetime.utcnow() - timedelta(hours=48)
    effective = func.coalesce(NewsItem.published_at, NewsItem.fetched_at)
    base = select(NewsItem).where(
        NewsItem.article_checked_at.is_(None), NewsItem.is_demo.is_(False), effective >= since,
    )
    viewed = db.execute(
        base.join(NewsView, NewsView.news_item_id == NewsItem.id)
        .order_by(NewsView.viewed_at.desc()).limit(limit)
    ).scalars().all()
    picked = list(viewed)
    if len(picked) < limit:
        important = db.execute(
            base.join(NewsSignal, NewsSignal.news_item_id == NewsItem.id)
            .where(NewsSignal.source_kind == "llm", NewsSignal.materiality.in_(("high", "medium")))
            .order_by((NewsSignal.materiality == "high").desc(), effective.desc())
            .limit(limit * 2)
        ).scalars().unique().all()
        seen = {i.id for i in picked}
        picked += [i for i in important if i.id not in seen][: limit - len(picked)]
    return picked


@logged()
def enrich(db: Session, items: list[NewsItem]) -> dict:
    """Read each story's article; stories that gained text go back for AI relabelling."""
    stats = {"ok": 0, "snippet": 0, "blocked": 0, "not_found": 0, "failed": 0, "relabel": 0}
    budget = _remaining_today(db)
    for item in items[:budget]:
        result = read_article(item.title, item.source_name)
        if result["status"] == "no_search":
            break
        item.article_checked_at = datetime.utcnow()
        item.article_status = result["status"]
        item.article_url = result["url"][:2000]
        text = result["text"].strip()
        stats[result["status"] if result["status"] in stats else "failed"] += 1
        # Only replace the body when we found more than the feed gave us.
        if len(text) > max(len(item.body or ""), len(item.title) + 40):
            item.body = text
            item.ai_checked_at = None  # relabel (and re-summarise) with the real text
            item.ai_attempts = 0
            stats["relabel"] += 1
        db.commit()
    return stats


def enrich_pending(db: Session, limit: int = PER_PASS) -> dict:
    if not search_available():
        return {"skipped": "no Firecrawl key"}
    return enrich(db, candidates(db, min(limit, _remaining_today(db))))


def publisher_from_title(title: str) -> str:
    """Google News titles end with " - Publisher"."""
    match = re.search(r"\s+[-|–]\s+([^-|–]{2,60})$", title or "")
    return match.group(1).strip() if match else ""


def article_job() -> dict:
    """Scheduler entry point: read a few important stories' articles."""
    from .db import SessionLocal

    if exchanges_only():  # the article search reads publisher sites
        return {"skipped": "exchange news only"}

    db = SessionLocal()
    try:
        return enrich_pending(db)
    except Exception:  # noqa: BLE001 - never kill the scheduler
        db.rollback()
        log.exception("Article reading job failed")
        return {"error": True}
    finally:
        db.close()


_reading: set[int] = set()
_reading_lock = threading.Lock()


@logged()
def read_now(item_id: int) -> None:
    """Background: read one opened story's article, then relabel it right away."""
    from .db import SessionLocal
    from .pipeline import label_pending

    with _reading_lock:
        if item_id in _reading:
            return  # already being read (story opened twice)
        _reading.add(item_id)
    db = SessionLocal()
    try:
        item = db.get(NewsItem, item_id)
        if item and is_filing(item):
            result = read_filings(db, [item])
            result["relabel"] = result.get("ok", 0)
        elif exchanges_only():
            return
        else:
            result = enrich_one(db, item_id)
    except Exception:  # noqa: BLE001
        db.rollback()
        log.exception("Reading article for story %s failed", item_id)
        return
    finally:
        db.close()
        with _reading_lock:
            _reading.discard(item_id)
    if result.get("relabel"):
        label_pending([item_id], 1)


@logged()
def enrich_one(db: Session, item_id: int) -> dict:
    item = db.get(NewsItem, item_id)
    if not item or item.article_checked_at is not None:
        return {"skipped": True}
    return enrich(db, [item])
