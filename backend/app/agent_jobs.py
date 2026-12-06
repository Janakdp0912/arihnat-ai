"""Persistent background jobs for agent batches.

Jobs used to live in a process-local ``dict``, so restarting the backend lost
every running batch and every finished result. They are now rows in
``agent_jobs``; the HTTP contract is unchanged, and each job also records token
usage and estimated cost so the bill is measurable instead of guessed.
"""

from __future__ import annotations

import threading
import time
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select

_LOCK = threading.Lock()


def _now() -> datetime:
    return datetime.utcnow()


def _stamp(value: datetime | None) -> str | None:
    return value.isoformat(timespec="seconds") if value else None


def _session():
    from .db import SessionLocal

    return SessionLocal()


def _model():
    from .models import AgentJob

    return AgentJob


def _serialise(row) -> dict[str, Any]:
    """The wire shape the frontend already polls."""
    params = row.params or {}
    return {
        "job_id": row.job_id,
        "kind": row.kind,
        "status": row.status,
        "limit": params.get("limit", 0),
        "market": params.get("market", "ALL"),
        "force": bool(params.get("force", False)),
        "total": row.total,
        "processed": row.processed,
        "succeeded": row.succeeded,
        "failed": row.failed,
        "results": row.results or [],
        "failures": row.failures or [],
        "error": row.error or "",
        "created_at": _stamp(row.created_at),
        "started_at": _stamp(row.started_at),
        "finished_at": _stamp(row.finished_at),
        # Usage meter (new): exact tokens, approximate USD.
        "model": row.model or "",
        "tokens_in": row.tokens_in,
        "tokens_out": row.tokens_out,
        "cost_usd": round(row.cost_usd or 0.0, 6),
    }


def _load(job_id: str, db=None):
    AgentJob = _model()
    own = db is None
    db = db or _session()
    try:
        return db.execute(
            select(AgentJob).where(AgentJob.job_id == job_id)
        ).scalars().first()
    finally:
        if own:
            db.close()


def _update(job_id: str, **values: Any) -> None:
    with _LOCK:
        db = _session()
        try:
            row = db.execute(
                select(_model()).where(_model().job_id == job_id)
            ).scalars().first()
            if row is None:
                return
            for key, value in values.items():
                setattr(row, key, value)
            db.commit()
        finally:
            db.close()


def _record_usage(job_id: str, result: dict, report_id: int, elapsed: float) -> None:
    """Append a success row and add its token cost to the job totals."""
    usage = result.get("usage") or {}
    with _LOCK:
        db = _session()
        try:
            AgentJob = _model()
            row = db.execute(
                select(AgentJob).where(AgentJob.job_id == job_id)
            ).scalars().first()
            if row is None:
                return
            results = list(row.results or [])
            results.append({
                "report_id": report_id,
                "headline": result.get("headline", ""),
                "sentiment": result.get("sentiment", ""),
                "model_used": result.get("model_used", ""),
                "summary": (result.get("summary") or "")[:300],
                "elapsed_seconds": round(elapsed, 2),
                "tokens_in": int(usage.get("tokens_in") or 0),
                "tokens_out": int(usage.get("tokens_out") or 0),
                "cost_usd": float(usage.get("cost_usd") or 0.0),
            })
            row.results = results
            row.succeeded = (row.succeeded or 0) + 1
            row.processed = (row.processed or 0) + 1
            row.tokens_in = (row.tokens_in or 0) + int(usage.get("tokens_in") or 0)
            row.tokens_out = (row.tokens_out or 0) + int(usage.get("tokens_out") or 0)
            row.cost_usd = (row.cost_usd or 0.0) + float(usage.get("cost_usd") or 0.0)
            if usage.get("model"):
                row.model = str(usage["model"])
            db.commit()
        finally:
            db.close()


def _record_failure(job_id: str, report_id: int, error: str) -> None:
    with _LOCK:
        db = _session()
        try:
            AgentJob = _model()
            row = db.execute(
                select(AgentJob).where(AgentJob.job_id == job_id)
            ).scalars().first()
            if row is None:
                return
            failures = list(row.failures or [])
            failures.append({"report_id": report_id, "error": error[:240]})
            row.failures = failures
            row.failed = (row.failed or 0) + 1
            row.processed = (row.processed or 0) + 1
            db.commit()
        finally:
            db.close()


def start_brokerage_job(limit: int, market: str, force: bool) -> str:
    """Create a persisted job row, then run it on a background thread."""
    job_id = uuid.uuid4().hex[:12]
    db = _session()
    try:
        db.add(
            _model()(
                job_id=job_id,
                kind="brokerage-summaries",
                status="queued",
                params={"limit": limit, "market": market.upper(), "force": bool(force)},
            )
        )
        db.commit()
    finally:
        db.close()

    thread = threading.Thread(
        target=_run_brokerage,
        args=(job_id, limit, market.upper(), force),
        daemon=True,
        name=f"brokerage-job-{job_id}",
    )
    thread.start()
    return job_id


def _run_brokerage(job_id: str, limit: int, market: str, force: bool) -> None:
    from .brokerage_agent_service import _candidate_ids, run_report

    _update(job_id, status="running", started_at=_now())
    try:
        ids = _candidate_ids(limit, market, force)
        _update(job_id, total=len(ids))
        for report_id in ids:
            started = time.time()
            try:
                result = run_report(report_id, force=force)
                _record_usage(job_id, result, report_id, time.time() - started)
            except Exception as exc:  # noqa: BLE001 - keep the batch going
                _record_failure(job_id, report_id, str(exc))
        _update(job_id, status="done", finished_at=_now())
    except Exception as exc:  # noqa: BLE001
        _update(job_id, status="failed", error=str(exc)[:400], finished_at=_now())


def get_job(job_id: str) -> dict[str, Any] | None:
    row = _load(job_id)
    return _serialise(row) if row is not None else None


def list_jobs(kind: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    AgentJob = _model()
    db = _session()
    try:
        stmt = select(AgentJob).order_by(AgentJob.created_at.desc()).limit(max(1, min(limit, 200)))
        if kind:
            stmt = stmt.where(AgentJob.kind == kind)
        return [_serialise(row) for row in db.execute(stmt).scalars().all()]
    finally:
        db.close()


def cost_summary(days: int = 30) -> dict[str, Any]:
    """Token and cost totals for the meter, grouped by job kind."""
    AgentJob = _model()
    days = max(1, min(int(days), 365))
    since = _now() - timedelta(days=days)
    db = _session()
    try:
        rows = db.execute(
            select(
                AgentJob.kind,
                func.count(AgentJob.id),
                func.coalesce(func.sum(AgentJob.tokens_in), 0),
                func.coalesce(func.sum(AgentJob.tokens_out), 0),
                func.coalesce(func.sum(AgentJob.cost_usd), 0.0),
            )
            .where(AgentJob.created_at >= since)
            .group_by(AgentJob.kind)
        ).all()
    finally:
        db.close()

    by_kind = [
        {
            "kind": row[0],
            "jobs": int(row[1] or 0),
            "tokens_in": int(row[2] or 0),
            "tokens_out": int(row[3] or 0),
            "cost_usd": round(float(row[4] or 0.0), 6),
        }
        for row in rows
    ]
    return {
        "days": days,
        "since": _stamp(since),
        "total": {
            "jobs": sum(item["jobs"] for item in by_kind),
            "tokens_in": sum(item["tokens_in"] for item in by_kind),
            "tokens_out": sum(item["tokens_out"] for item in by_kind),
            "cost_usd": round(sum(item["cost_usd"] for item in by_kind), 6),
        },
        "by_kind": by_kind,
    }
