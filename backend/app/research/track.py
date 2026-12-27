"""Broker track record: did the targets come true?

Every research call with a target is followed from its report date using daily
closes (Angel One). The rules are fixed and simple,
and no AI is involved:

* base price: the price stated in the report, else the first close after the
  report date;
* direction: up when the target is above the base price, else down;
* hit: a close at or beyond the target within HORIZON_DAYS (brokers' targets
  are usually 12-month targets);
* missed: the horizon passed without a hit; open: still inside the horizon.

Hit and missed are final. Brokers are ranked only once they have enough
resolved calls; before that the scorecard says it is too early.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from ..brokers import ALLOWED_NAMES
from ..logging_setup import logged
from ..analytics import yahoo_symbol
from ..price_history import _series
from .consolidate import _when
from .models import ResearchCall, ResearchCallOutcome, ResearchReport

log = logging.getLogger(__name__)

HORIZON_DAYS = 365
MIN_RESOLVED = 5  # resolved calls a broker needs before it gets a hit rate


def _tracked_calls(db: Session) -> list[ResearchCall]:
    return db.execute(
        select(ResearchCall).join(ResearchReport)
        .options(joinedload(ResearchCall.report))
        .where(
            ResearchCall.call_type == "research",
            ResearchCall.duplicate_of.is_(None),
            ResearchCall.target_price.is_not(None),
            ResearchCall.symbol != "",
            ResearchReport.status == "read",
            ResearchReport.broker.in_(ALLOWED_NAMES),
        )
    ).scalars().unique().all()


def evaluate(
    target: float, base_price: float | None, base_date: str, report_price: float | None,
    dates: list[str], closes: list[float], today: date, rating: str = "",
) -> dict:
    """Outcome fields for one call from a close series (pure; unit-tested)."""
    after = [(d, c) for d, c in zip(dates, closes) if d > base_date]
    base_source = "report"
    if report_price is None:
        if not after:
            return {"status": "open", "note": "No close after the report date yet."}
        base_price, base_source = after[0][1], "close"
    else:
        base_price = report_price
    if not base_price or target == base_price:
        return {"status": "no_data", "note": "Target equals the base price; nothing to track."}
    up = target > base_price
    if (rating == "buy" and not up) or (rating == "sell" and up):
        return {"status": "no_data",
                "note": f"A {rating.title()} call with its target on the other side of the price; not tracked."}
    horizon_end = (date.fromisoformat(base_date) + timedelta(days=HORIZON_DAYS)).isoformat()
    in_horizon = [(d, c) for d, c in after if d <= horizon_end]
    out = {
        "direction": "up" if up else "down", "base_price": round(base_price, 4),
        "base_source": base_source, "horizon_end": horizon_end, "note": "",
    }
    if in_horizon:
        last_d, last_c = in_horizon[-1]
        extreme = max(c for _, c in in_horizon) if up else min(c for _, c in in_horizon)
        out.update({
            "last_date": last_d, "last_close": round(last_c, 4),
            "return_pct": round((last_c / base_price - 1) * 100, 2),
            "best_pct": round(((extreme / base_price - 1) if up else (1 - extreme / base_price)) * 100, 2),
        })
    for d, c in in_horizon:
        if (up and c >= target) or (not up and c <= target):
            days = (date.fromisoformat(d) - date.fromisoformat(base_date)).days
            out.update({"status": "hit", "hit_date": d, "days_to_hit": days})
            return out
    out["status"] = "missed" if today.isoformat() > horizon_end else "open"
    return out


@logged()
def update_outcomes(db: Session) -> dict:
    """Create or refresh outcomes for tracked calls. Hit/missed rows are final."""
    calls = _tracked_calls(db)
    existing = {o.call_id: o for o in db.execute(select(ResearchCallOutcome)).scalars()}
    todo: dict[tuple[str, str], list[ResearchCall]] = {}
    for call in calls:
        row = existing.get(call.id)
        if row and row.status in ("hit", "missed"):
            continue
        todo.setdefault((call.symbol, call.exchange or "NSE"), []).append(call)
    stats = {"tracked": len(calls), "checked": 0, "hit": 0, "missed": 0, "open": 0, "no_data": 0}
    today = datetime.utcnow().date()
    for (symbol, exchange), group in todo.items():
        series, _source = _series(yahoo_symbol(symbol, exchange), "2y", "1d")
        for call in group:
            base_date = _when(call).date().isoformat()
            if series:
                dates, closes, _ = series
                result = evaluate(call.target_price, None, base_date, call.price_in_report,
                                  dates, closes, today, call.rating or "")
            else:
                result = {"status": "no_data", "note": "No price history available."}
            row = existing.get(call.id)
            if row is None:
                row = ResearchCallOutcome(call_id=call.id, target=call.target_price)
                db.add(row)
                existing[call.id] = row
            row.broker = call.report.broker or ""
            row.symbol, row.exchange, row.rating = symbol, exchange, call.rating or ""
            row.target, row.base_date = call.target_price, base_date
            for key, value in result.items():
                setattr(row, key, value)
            row.checked_at = datetime.utcnow()
            stats["checked"] += 1
            stats[row.status] = stats.get(row.status, 0) + 1
        db.commit()
    return stats


def scorecard(db: Session) -> dict:
    """Per-broker record. A hit rate is given only with MIN_RESOLVED resolved calls."""
    rows = db.execute(select(ResearchCallOutcome).where(ResearchCallOutcome.status != "no_data")).scalars().all()
    brokers: dict[str, dict] = {}
    for row in rows:
        b = brokers.setdefault(row.broker or "Unknown", {
            "broker": row.broker or "Unknown", "tracked": 0, "hit": 0, "missed": 0, "open": 0,
            "_days": [], "_open_moves": [],
        })
        b["tracked"] += 1
        b[row.status] = b.get(row.status, 0) + 1
        if row.status == "hit" and row.days_to_hit is not None:
            b["_days"].append(row.days_to_hit)
        if row.status == "open" and row.return_pct is not None:
            # Move so far in the call's direction (positive = going the broker's way).
            b["_open_moves"].append(row.return_pct if row.direction == "up" else -row.return_pct)
    out = []
    for b in brokers.values():
        resolved = b["hit"] + b["missed"]
        days, moves = b.pop("_days"), b.pop("_open_moves")
        b["resolved"] = resolved
        b["hit_rate"] = round(b["hit"] / resolved * 100, 1) if resolved >= MIN_RESOLVED else None
        b["avg_days_to_hit"] = round(sum(days) / len(days)) if days else None
        b["open_avg_move_pct"] = round(sum(moves) / len(moves), 2) if moves else None
        out.append(b)
    out.sort(key=lambda b: (b["hit_rate"] is None, -(b["hit_rate"] or 0), -b["tracked"]))
    checked = max((r.checked_at for r in rows if r.checked_at), default=None)
    return {
        "brokers": out, "min_resolved": MIN_RESOLVED, "horizon_days": HORIZON_DAYS,
        "checked_at": checked,
        "method": (
            "A target counts as hit when a daily close reaches it within 12 months of the report. "
            "Base price is the price stated in the report, else the first close after it. "
            "Closes are from Angel One (NSE/BSE), not adjusted for dividends. Hit rates appear "
            f"only after {MIN_RESOLVED} calls are resolved (hit or missed)."
        ),
    }


def recent_outcomes(db: Session, limit: int = 60) -> list[ResearchCallOutcome]:
    return db.execute(
        select(ResearchCallOutcome).order_by(ResearchCallOutcome.base_date.desc()).limit(limit)
    ).scalars().all()


def track_job() -> dict:
    """Scheduler entry point (own session)."""
    from ..db import SessionLocal

    db = SessionLocal()
    try:
        return update_outcomes(db)
    except Exception:  # noqa: BLE001 - never kill the scheduler
        db.rollback()
        log.exception("Broker track record update failed")
        return {"error": True}
    finally:
        db.close()
