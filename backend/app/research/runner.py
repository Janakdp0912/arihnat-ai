"""The daily research agent: one run walks every stage, resuming unfinished work."""

from __future__ import annotations

import asyncio
import logging
import threading
from datetime import datetime, timedelta

from sqlalchemy import func, select, or_

from ..logging_setup import logged, summarise
from ..brokers import ALLOWED_NAMES
from ..db import SessionLocal
from ..llm import USAGE, ai_available
from ..pipeline import ingest_brokerage
from .consolidate import build_view, mark_duplicate_calls
from .documents import (
    discover_listings, discover_pdfs, download_and_read, import_news_calls, ocr_report, reread_long_report,
)
from .extract import read_report
from .models import ResearchCall, ResearchReport, ResearchRun
from .parallel import clear as clear_progress, map_parallel, set_stage

log = logging.getLogger(__name__)

MAX_DISCOVER = 40
MAX_DOWNLOAD = 30
MAX_READ = 80
MAX_ATTEMPTS = 3
MAX_OCR = 4  # scanned PDFs transcribed per run (one AI call per page)
MAX_REREAD = 10  # long reports first read with only 6 pages
CATCH_UP_HOURS = 20

_run_lock = threading.Lock()


MAX_NEWS_ARTICLES = 15


def read_news_articles(db, limit: int = MAX_NEWS_ARTICLES) -> dict:
    """Give the AI the article behind a news-reported call (robots.txt respected)."""
    from ..article_text import publisher_from_title, read_article
    from ..firecrawl_client import available

    stats: dict = {}
    if not available():
        return {"skipped": "no Firecrawl key"}
    queue = db.execute(
        select(ResearchReport).where(
            ResearchReport.kind == "news", ResearchReport.status == "downloaded",
            ResearchReport.article_status.in_(("", None)),
        ).order_by(ResearchReport.id.desc()).limit(limit)
    ).scalars().all()
    # The searches run a few at a time; the results are stored one by one here.
    results = map_parallel(
        "Reading news articles", [r.title for r in queue],
        lambda title: read_article(title, publisher_from_title(title)),
    )
    for report, (ok, result) in zip(queue, results):
        if not ok or result["status"] == "no_search":
            continue
        report.article_status = result["status"]
        text = result["text"].strip()
        if len(text) > len(report.text or ""):
            # Headline first so the AI still sees what the feed reported.
            report.text = f"{report.title}\n\n{text}"[:8000]
        stats[result["status"]] = stats.get(result["status"], 0) + 1
    db.commit()
    return stats


def is_running() -> bool:
    return _run_lock.locked()


SEARCH_EVERY_HOURS = 20


def searched_recently(db, hours: int = SEARCH_EVERY_HOURS) -> bool:
    """Did a run in the last `hours` already search broker sites?"""
    since = datetime.utcnow() - timedelta(hours=hours)
    runs = db.execute(
        select(ResearchRun).where(ResearchRun.started_at >= since, ResearchRun.status.in_(("ok", "partial")))
    ).scalars()
    return any(((r.stats or {}).get("discover") or {}).get("searched") for r in runs)


def _download_one(report_id: int) -> str:
    """Download one report in a session of its own (called from a worker thread)."""
    db = SessionLocal()
    try:
        report = db.get(ResearchReport, report_id)
        try:
            download_and_read(db, report)
        except Exception as exc:  # noqa: BLE001 - one bad file must not stop the run
            db.rollback()
            report = db.get(ResearchReport, report_id)
            report.status, report.status_note = "failed", f"unexpected: {type(exc).__name__}"
            log.exception("Research download failed for %s", report_id)
        db.commit()
        return report.status
    finally:
        db.close()


def _read_one(report_id: int) -> dict:
    """AI-read one report in a session of its own; returns counts and the symbols it touched."""
    out = {"read": 0, "no_calls": 0, "calls": 0, "ai_failed": 0, "symbols": set(), "error": None}
    db = SessionLocal()
    try:
        report = db.get(ResearchReport, report_id)
        try:
            count = read_report(db, report)
            out["calls"] += count
            out["read" if count else "no_calls"] += 1
            out["symbols"].update(c.symbol for c in report.calls if c.symbol)
        except RuntimeError:
            report.attempts += 1
            out["ai_failed"] += 1
            if report.attempts > MAX_ATTEMPTS:
                report.status, report.status_note = "failed", "AI could not read this report."
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            out["ai_failed"] += 1
            out["error"] = f"report {report_id}: {type(exc).__name__}"
            log.exception("Research read failed for %s", report_id)
        db.commit()
        return out
    finally:
        db.close()


def _view_one(symbol: str) -> bool:
    """Rebuild one company's view in a session of its own."""
    db = SessionLocal()
    try:
        return build_view(db, symbol) is not None
    except RuntimeError:
        return False
    except Exception:  # noqa: BLE001
        db.rollback()
        log.exception("Company view failed for %s", symbol)
        return False
    finally:
        db.close()


@logged()
def run_research(
    trigger: str = "schedule", search: bool | None = None, search_hours: int = SEARCH_EVERY_HOURS,
) -> dict:
    """Run every stage once. Returns the run's stats (or a 'busy' note).

    search: True always searches broker sites (manual run), False never does
    (evening pass: news calls and retries only), None searches only if no run
    searched in the last ``search_hours`` (morning job, startup catch-up, and a
    manual run, which uses a shorter window).
    """
    if not _run_lock.acquire(blocking=False):
        return {"status": "busy", "note": "A research run is already in progress."}
    db = SessionLocal()
    cost_before = USAGE["cost_usd"]
    run = ResearchRun(trigger=trigger, status="running", stats={}, errors=[])
    db.add(run)
    db.commit()
    stats: dict = {}
    errors: list[str] = []
    try:
        # 1. Discover new PDFs on approved broker sites, and news-reported calls.
        if search is None:
            search = not searched_recently(db, search_hours)
        if search:
            found = discover_pdfs(db, MAX_DISCOVER)
            errors.extend(found.pop("errors", []))
            stats["discover"] = found
            log.info("Research stage discover: %s", summarise(stats["discover"]))
        else:
            stats["discover"] = {"searched": 0, "note": "broker sites were searched recently; only new and waiting reports were processed"}
            log.info("Research stage discover: %s", summarise(stats["discover"]))
        # Brokers' own research pages: every run (free, robots-checked).
        set_stage("Reading broker research pages")
        listed = discover_listings(db, MAX_DISCOVER)
        errors.extend(listed.pop("errors", []))
        stats["listings"] = listed
        log.info("Research stage listings: %s", summarise(stats["listings"]))
        set_stage("Importing calls from the news")
        # Bank calls (Goldman, Jefferies, ...) exist only in news: collect them first,
        # so the daily run does not depend on someone running the pipeline by hand.
        try:
            stats["brokerage_news"] = asyncio.run(ingest_brokerage(db))
        except Exception as exc:  # noqa: BLE001 - a feed outage must not stop the run
            db.rollback()
            errors.append(f"Brokerage news: {type(exc).__name__}")
        stats["news_import"] = import_news_calls(db)
        log.info("Research stage news_import: %s", summarise(stats["news_import"]))

        # 2. Download and extract text, oldest first.
        downloaded = {"ok": 0, "skipped": 0, "failed": 0, "duplicate": 0}
        queue_ids = list(db.execute(
            select(ResearchReport.id).where(
                ResearchReport.status == "discovered", ResearchReport.attempts < MAX_ATTEMPTS,
            ).order_by(ResearchReport.id).limit(MAX_DOWNLOAD)
        ).scalars())
        for ok, status in map_parallel("Downloading reports", queue_ids, _download_one):
            status = status if ok else "failed"
            bucket = {"downloaded": "ok", "no_calls": "ok"}.get(status, status)
            downloaded[bucket if bucket in downloaded else "failed"] += 1
        stats["download"] = downloaded
        log.info("Research stage download: %s", summarise(stats["download"]))

        # 2b. News-reported calls: read the publisher's article, not just the headline.
        stats["news_articles"] = read_news_articles(db)
        log.info("Research stage news_articles: %s", summarise(stats["news_articles"]))

        # 2c. Scanned PDFs: transcribe the first pages from images (AI vision).
        ocr = {"transcribed": 0, "empty": 0, "failed": 0}
        if ai_available():
            for report in db.execute(
                select(ResearchReport).where(ResearchReport.status == "scanned")
                .order_by(ResearchReport.id.desc()).limit(MAX_OCR)
            ).scalars().all():
                ocr_report(report)
                ocr["transcribed" if report.status == "downloaded" else
                    "empty" if report.status == "no_calls" else "failed"] += 1
                db.commit()
        stats["ocr"] = ocr
        log.info("Research stage ocr: %s", summarise(stats["ocr"]))

        # 2d. Long reports read before later pages were kept: read them again.
        reread = 0
        for report in db.execute(
            select(ResearchReport).where(
                ResearchReport.kind == "pdf", ResearchReport.text_pages == 0,
                ResearchReport.page_count > 6, ResearchReport.status.in_(("read", "no_calls")),
            ).limit(MAX_REREAD)
        ).scalars().all():
            reread += reread_long_report(report)
            db.commit()
        stats["reread_long"] = reread
        log.info("Research stage reread_long: %s", summarise(stats["reread_long"]))

        # 3. AI read of every report with text, PDFs first.
        read = {"read": 0, "no_calls": 0, "calls": 0, "ai_failed": 0}
        touched: set[str] = set()
        if ai_available():
            queue_ids = list(db.execute(
                select(ResearchReport.id).where(
                    ResearchReport.status == "downloaded", ResearchReport.attempts < MAX_ATTEMPTS + 1,
                ).order_by((ResearchReport.kind == "news"), ResearchReport.id).limit(MAX_READ)
            ).scalars())
            for ok, outcome in map_parallel("Reading reports with AI", queue_ids, _read_one):
                if not ok:
                    read["ai_failed"] += 1
                    errors.append(f"read failed: {type(outcome).__name__}")
                    continue
                for key in ("read", "no_calls", "calls", "ai_failed"):
                    read[key] += outcome[key]
                touched.update(outcome["symbols"])
                if outcome["error"]:
                    errors.append(outcome["error"])
        else:
            errors.append("No AI key: reports wait unread until one is set.")
        stats["read"] = read
        log.info("Research stage read: %s", summarise(stats["read"]))

        # 4. Duplicates across sources, then company views that changed.
        stats["duplicates_marked"] = mark_duplicate_calls(db, touched)
        log.info("Research stage duplicates_marked: %s", summarise(stats["duplicates_marked"]))
        # Rating changes the report did not state: compare with the broker's previous call.
        from .changes import infer_from_history

        stats["changes_from_history"] = infer_from_history(db, touched)
        log.info("Research stage changes_from_history: %s", summarise(stats["changes_from_history"]))
        views = {"built": 0, "failed": 0}
        for ok, built in map_parallel("Building company views", sorted(touched), _view_one):
            views["built" if ok and built else "failed"] += 1
        stats["views"] = views
        log.info("Research stage views: %s", summarise(stats["views"]))

        run.status = "partial" if errors or read["ai_failed"] or views["failed"] else "ok"
    except Exception as exc:  # noqa: BLE001 - record the failure, never crash the scheduler
        db.rollback()
        log.exception("Research run failed")
        run.status = "failed"
        errors.append(f"run failed: {type(exc).__name__}: {str(exc)[:200]}")
    finally:
        run.finished_at = datetime.utcnow()
        run.stats = stats
        run.errors = errors[:30]
        run.cost_usd = round(USAGE["cost_usd"] - cost_before, 6)
        db.commit()
        result = {"status": run.status, "run_id": run.id, **stats, "errors": errors}
        db.close()
        clear_progress()
        _run_lock.release()
    log.info("Research run %s: %s", result["run_id"], result["status"])
    return result


def last_success(db) -> ResearchRun | None:
    return db.execute(
        select(ResearchRun).where(ResearchRun.status.in_(("ok", "partial")))
        .order_by(ResearchRun.started_at.desc())
    ).scalars().first()


def catch_up() -> None:
    """At startup: run if the last successful run is older than CATCH_UP_HOURS."""
    db = SessionLocal()
    try:
        # Nothing runs yet in this process, so any "running" row is from a
        # backend that stopped mid-run.
        for stale in db.execute(select(ResearchRun).where(ResearchRun.status == "running")).scalars():
            stale.status = "failed"
            stale.finished_at = stale.finished_at or datetime.utcnow()
            stale.errors = [*(stale.errors or []), "interrupted: the backend restarted during the run"]
        db.commit()
        latest = last_success(db)
        due = latest is None or latest.started_at < datetime.utcnow() - timedelta(hours=CATCH_UP_HOURS)
    finally:
        db.close()
    if due:
        run_research("startup")


def counts(db) -> dict:
    """Status figures, for the listed brokers only (and reports not yet attributed)."""
    listed = or_(ResearchReport.broker.in_(ALLOWED_NAMES), ResearchReport.broker == "")
    return {
        "reports": db.scalar(select(func.count()).select_from(ResearchReport).where(listed)) or 0,
        "pdf_reports": db.scalar(
            select(func.count()).select_from(ResearchReport).where(ResearchReport.kind == "pdf",
                                                                   ResearchReport.status == "read", listed)
        ) or 0,
        "calls": db.scalar(
            select(func.count()).select_from(ResearchCall).join(ResearchReport).where(listed)
        ) or 0,
        "waiting": db.scalar(
            select(func.count()).select_from(ResearchReport).where(
                ResearchReport.status.in_(("discovered", "downloaded", "scanned")), listed)
        ) or 0,
    }
