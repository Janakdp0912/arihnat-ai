"""HTTP API for the Reports tab (mounted under /api/research)."""

from __future__ import annotations

import asyncio
import threading
from datetime import datetime, timedelta

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import joinedload

from ..analytics import yahoo_symbol
from ..brokers import ALLOWED_NAMES, allowed_broker
from ..db import SessionLocal
from ..quotes import quotes_for
from .consolidate import active_calls, numbers, verify_view
from .documents import stored_pdf
from .models import ResearchCall, ResearchCompanyView, ResearchReport, ResearchRun, ResearchSource
from .parallel import snapshot as progress_snapshot
from .runner import counts, is_running, last_success, run_research
from .sources import BROKERS
from .changes import rating_changes

router = APIRouter(prefix="/research", tags=["research"])

DISCLAIMER = (
    "Analyst views are the brokers' own. AI reads are interpretations, not predictions. "
    "Prices are from Angel One. Not investment advice."
)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() + "Z" if value else None


def _quotes(pairs: set[tuple[str, str]]) -> dict[tuple[str, str], dict]:
    """Angel One quotes for (symbol, exchange) pairs."""
    keyed = {yahoo_symbol(s, e): (s, e) for s, e in pairs if s}
    if not keyed:
        return {}
    found = quotes_for(list(keyed))
    return {keyed[k]: v for k, v in found.items() if v}


def _price_block(quote: dict | None, target: float | None) -> dict:
    price = quote.get("price") if quote else None
    upside = round((target / price - 1) * 100, 2) if price and target else None
    return {
        "price": price,
        "change": quote.get("change") if quote else None,
        "change_percent": quote.get("change_percent") if quote else None,
        "as_of": _iso(quote.get("as_of")) if quote else None,
        "upside_percent": upside,
    }


def _call_out(call: ResearchCall, quote: dict | None = None) -> dict:
    report = call.report
    return {
        "id": call.id,
        "report_id": call.report_id,
        "company": call.company_name,
        "symbol": call.symbol or "UNKNOWN",
        "exchange": call.exchange,
        "broker": report.broker or "Broker not named",
        "kind": report.kind,
        "published_at": _iso(report.published_at or report.discovered_at),
        "rating_raw": call.rating_raw,
        "rating": call.rating,
        "target_price": call.target_price,
        "prior_target": call.prior_target,
        "price_in_report": call.price_in_report,
        "currency": call.currency,
        "summary": call.summary,
        "positives": call.positives,
        "negatives": call.negatives,
        "outlook": call.outlook,
        "call_type": call.call_type,
        "evidence": call.evidence,
        "duplicate_of": call.duplicate_of,
        "report_title": report.title,
        "source_url": report.source_url,
        "has_pdf": bool(report.file_path),
        "market": _price_block(quote, call.target_price),
    }


# --------------------------------------------------------------------------- #
# Latest reports
# --------------------------------------------------------------------------- #
def _latest(q: str, broker: str, outlook: str, rating: str, kind: str, days: int, limit: int, offset: int) -> dict:
    db = SessionLocal()
    try:
        effective = func.coalesce(ResearchReport.published_at, ResearchReport.discovered_at)
        stmt = (
            select(ResearchCall).join(ResearchReport)
            .options(joinedload(ResearchCall.report))
            .where(
                ResearchReport.status == "read",
                ResearchReport.broker.in_(ALLOWED_NAMES),
                ResearchCall.duplicate_of.is_(None),
                effective >= datetime.utcnow() - timedelta(days=days),
            )
        )
        if q:
            like = f"%{q.strip()}%"
            stmt = stmt.where(or_(ResearchCall.company_name.ilike(like), ResearchCall.symbol.ilike(like)))
        if broker:
            stmt = stmt.where(ResearchReport.broker.ilike(f"%{broker.strip()}%"))
        if outlook in ("up", "down", "same"):
            stmt = stmt.where(ResearchCall.outlook == outlook)
        if rating in ("buy", "hold", "sell"):
            stmt = stmt.where(ResearchCall.rating == rating)
        if kind in ("pdf", "news"):
            stmt = stmt.where(ResearchReport.kind == kind)
        total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
        calls = db.execute(
            stmt.order_by(effective.desc(), ResearchCall.id.desc()).offset(offset).limit(limit)
        ).scalars().unique().all()
        quotes = _quotes({(c.symbol, c.exchange) for c in calls})
        brokers = sorted({
            b for b in db.execute(
                select(ResearchReport.broker)
                .where(ResearchReport.status == "read", ResearchReport.broker.in_(ALLOWED_NAMES)).distinct()
            ).scalars() if b
        })
        return {
            "total": total,
            "items": [_call_out(c, quotes.get((c.symbol, c.exchange))) for c in calls],
            "brokers": brokers,
            "disclaimer": DISCLAIMER,
        }
    finally:
        db.close()


@router.get("/reports")
async def latest_reports(
    q: str = Query("", max_length=80),
    broker: str = Query("", max_length=80),
    outlook: str = "",
    rating: str = "",
    kind: str = "",
    days: int = Query(30, ge=1, le=365),
    limit: int = Query(30, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    """Newest company calls across reports, one row per company per report."""
    return await asyncio.to_thread(_latest, q, broker, outlook, rating, kind, days, limit, offset)


def _report(report_id: int) -> dict | None:
    db = SessionLocal()
    try:
        report = db.get(ResearchReport, report_id)
        if not report or (report.broker and not allowed_broker(report.broker)):
            return None
        quotes = _quotes({(c.symbol, c.exchange) for c in report.calls})
        return {
            "id": report.id,
            "kind": report.kind,
            "broker": report.broker or "Broker not named",
            "title": report.title,
            "report_type": report.report_type,
            "published_at": _iso(report.published_at or report.discovered_at),
            "discovered_at": _iso(report.discovered_at),
            "source_url": report.source_url,
            "has_pdf": bool(report.file_path),
            "page_count": report.page_count,
            "status": report.status,
            "status_note": report.status_note,
            "model": report.model,
            "calls": [_call_out(c, quotes.get((c.symbol, c.exchange))) for c in report.calls],
            "disclaimer": DISCLAIMER,
        }
    finally:
        db.close()


@router.get("/reports/{report_id}")
async def report_detail(report_id: int):
    result = await asyncio.to_thread(_report, report_id)
    if result is None:
        raise HTTPException(404, "Report not found")
    return result


@router.get("/reports/{report_id}/pdf")
def report_pdf(report_id: int, download: bool = False):
    """The stored copy of the broker's PDF (kept for private use)."""
    db = SessionLocal()
    try:
        report = db.get(ResearchReport, report_id)
        path = stored_pdf(report) if report else None
        if not report or not path or (report.broker and not allowed_broker(report.broker)):
            raise HTTPException(404, "No stored PDF for this report")
        safe = "".join(ch for ch in (report.broker or "report") if ch.isalnum() or ch in " -_")[:40]
        name = f"{safe.strip() or 'report'}-{report.id}.pdf"
    finally:
        db.close()
    return FileResponse(
        path, media_type="application/pdf", filename=name,
        content_disposition_type="attachment" if download else "inline",
    )


# --------------------------------------------------------------------------- #
# Company analysis
# --------------------------------------------------------------------------- #
def _latest_view(db, symbol: str) -> ResearchCompanyView | None:
    view = db.execute(
        select(ResearchCompanyView).where(ResearchCompanyView.symbol == symbol)
        .order_by(ResearchCompanyView.generated_at.desc())
    ).scalars().first()
    # Calls since removed leave nothing to check the text against, so hide the view.
    if view and view.call_ids and db.scalar(
        select(func.count()).select_from(ResearchCall).where(ResearchCall.id.in_(view.call_ids))
    ) < len(view.call_ids):
        return None
    # A summary written from a broker outside the list must not be shown.
    if view and view.call_ids and db.scalar(
        select(func.count()).select_from(ResearchCall).join(ResearchReport)
        .where(ResearchCall.id.in_(view.call_ids), ResearchReport.broker.not_in(ALLOWED_NAMES))
    ):
        return None
    return view


def _view_out(db, view: ResearchCompanyView | None, call_ids: list[int]) -> dict | None:
    if not view:
        return None
    # Checked on the way out too, so views written before the number check are covered.
    calls = db.execute(
        select(ResearchCall).options(joinedload(ResearchCall.report))
        .where(ResearchCall.id.in_(view.call_ids or []))
    ).scalars().unique().all()
    summary, positives, negatives = verify_view(calls, view.summary, view.positives, view.negatives)
    return {
        "outlook": view.outlook, "consensus": view.consensus, "summary": summary,
        "positives": positives, "negatives": negatives, "model": view.model,
        "generated_at": _iso(view.generated_at),
        # The view was written from these calls; if newer calls arrived since,
        # the next run writes a new version.
        "up_to_date": sorted(view.call_ids) == sorted(call_ids),
    }


def _companies(q: str, min_reports: int) -> dict:
    db = SessionLocal()
    try:
        since = datetime.utcnow() - timedelta(days=90)
        symbols = db.execute(
            select(ResearchCall.symbol, ResearchCall.exchange).join(ResearchReport)
            .where(
                ResearchCall.symbol != "", ResearchCall.duplicate_of.is_(None),
                ResearchReport.status == "read",
                ResearchReport.broker.in_(ALLOWED_NAMES),
                func.coalesce(ResearchReport.published_at, ResearchReport.discovered_at) >= since,
            ).distinct()
        ).all()
        rows = []
        for symbol, exchange in symbols:
            calls = active_calls(db, symbol)
            if len(calls) < min_reports or not calls:
                continue
            name = calls[0].company_name
            if q and q.casefold() not in name.casefold() and q.upper() not in symbol:
                continue
            stats = numbers(calls)
            view = _latest_view(db, symbol)
            outlooks = {o: sum(1 for c in calls if c.outlook == o) for o in ("up", "down", "same")}
            rows.append({
                "symbol": symbol, "exchange": exchange, "company": name,
                "reports": len(calls), "brokers": sorted({c.report.broker for c in calls if c.report.broker}),
                "latest_at": _iso(max(c.report.published_at or c.report.discovered_at for c in calls)),
                **stats, "ai_outlooks": outlooks,
                "view_outlook": view.outlook if view else None,
                "view_consensus": view.consensus if view else None,
            })
        # Most brokers first; among equals, the most recent call first.
        rows.sort(key=lambda r: r["latest_at"] or "", reverse=True)
        rows.sort(key=lambda r: r["reports"], reverse=True)
        quotes = _quotes({(r["symbol"], r["exchange"]) for r in rows[:80]})
        for row in rows:
            row["market"] = _price_block(quotes.get((row["symbol"], row["exchange"])), row["avg_target"])
        return {"items": rows, "disclaimer": DISCLAIMER}
    finally:
        db.close()


@router.get("/companies")
async def companies(q: str = Query("", max_length=80), min_reports: int = Query(1, ge=1, le=20)):
    """One row per company with broker counts, target range and price."""
    return await asyncio.to_thread(_companies, q.strip(), min_reports)


def _company(symbol: str) -> dict | None:
    db = SessionLocal()
    try:
        calls = active_calls(db, symbol)
        if not calls:
            return None
        quote = _quotes({(symbol, calls[0].exchange)}).get((symbol, calls[0].exchange))
        stats = numbers(calls)
        history = db.execute(
            select(ResearchCall).join(ResearchReport).options(joinedload(ResearchCall.report))
            .where(ResearchCall.symbol == symbol, ResearchReport.status == "read", ResearchReport.broker.in_(ALLOWED_NAMES))
            .order_by(ResearchCall.id.desc()).limit(40)
        ).scalars().unique().all()
        return {
            "symbol": symbol, "exchange": calls[0].exchange, "company": calls[0].company_name,
            **stats,
            "market": _price_block(quote, stats["avg_target"]),
            "calls": [_call_out(c, quote) for c in calls],
            "history": [_call_out(c) for c in history if c.id not in {x.id for x in calls}],
            "view": _view_out(db, _latest_view(db, symbol), [c.id for c in calls]),
            "disclaimer": DISCLAIMER,
        }
    finally:
        db.close()


@router.get("/companies/{symbol}")
async def company_detail(symbol: str):
    result = await asyncio.to_thread(_company, symbol.strip().upper()[:30])
    if result is None:
        raise HTTPException(404, "No recent broker calls for this stock")
    return result


def _changes(days: int) -> dict:
    db = SessionLocal()
    try:
        return rating_changes(db, days)
    finally:
        db.close()


@router.get("/rating-changes")
async def rating_changes_list(days: int = Query(7, ge=1, le=90)):
    """New Buys (upgraded or initiated at Buy) and Downgrades to Sell, with proof."""
    return await asyncio.to_thread(_changes, days)


# --------------------------------------------------------------------------- #
# Agent status
# --------------------------------------------------------------------------- #
MANUAL_SEARCH_HOURS = 3


@router.post("/run")
def run_now(search: str = Query("auto", pattern="^(auto|always)$")):
    """Start a research run in the background (no-op if one is running).

    ``auto`` searches the broker sites only when no run did in the last few
    hours (otherwise it just processes new and waiting reports, which is quick);
    ``always`` forces the full search.
    """
    if is_running():
        return {"started": False, "note": "A run is already in progress."}
    force = True if search == "always" else None
    threading.Thread(
        target=run_research, args=("manual", force, MANUAL_SEARCH_HOURS), name="research-run", daemon=True,
    ).start()
    return {
        "started": True,
        "note": "Full search started. This can take a minute or two." if force
        else "Checking for new reports. A full search runs only if none ran in the last "
             f"{MANUAL_SEARCH_HOURS} hours.",
    }


def _status() -> dict:
    db = SessionLocal()
    try:
        runs = db.execute(select(ResearchRun).order_by(ResearchRun.started_at.desc()).limit(5)).scalars().all()
        success = last_success(db)
        sources = db.execute(
            select(ResearchSource).where(ResearchSource.key.in_([b["key"] for b in BROKERS]))
            .order_by(ResearchSource.name)
        ).scalars().all()
        return {
            "running": is_running(),
            "progress": progress_snapshot() if is_running() else None,
            "last_success_at": _iso(success.finished_at or success.started_at) if success else None,
            "schedule": "Broker sites searched daily at 06:45 IST; broker research pages and news calls also at 19:30",
            "counts": counts(db),
            "runs": [
                {
                    "id": r.id, "trigger": r.trigger, "status": r.status,
                    "started_at": _iso(r.started_at), "finished_at": _iso(r.finished_at),
                    "stats": r.stats, "errors": r.errors, "cost_usd": r.cost_usd,
                }
                for r in runs
            ],
            "sources": [
                {
                    "key": s.key, "name": s.name, "domain": s.domain, "enabled": s.enabled,
                    "reports_found": s.reports_found, "last_found_at": _iso(s.last_found_at),
                    "last_checked_at": _iso(s.last_checked_at), "last_error": s.last_error,
                }
                for s in sources
            ],
        }
    finally:
        db.close()


@router.get("/status")
async def status():
    return await asyncio.to_thread(_status)
