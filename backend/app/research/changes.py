"""Rating changes: which stocks brokers newly rate Buy, and which they cut to Sell.

A change is known in one of two ways:

* "report": the report or headline says so ("upgrade to BUY from HOLD",
  "initiate with SELL"), and the quote was found in the text;
* "history": the same broker's previous call on the stock had a different
  rating (Buy > Hold > Sell; Accumulate/Add count as Buy, Reduce as Sell).

A call with neither is "not known" and never shown as a change.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from ..brokers import ALLOWED_NAMES
from ..logging_setup import logged
from .consolidate import _broker_key, _when
from .models import ResearchCall, ResearchReport
from .recent import call_text, describe, recent_calls

RANK = {"sell": 0, "hold": 1, "buy": 2}


def _research_calls(db: Session, symbols: set[str] | None = None) -> list[ResearchCall]:
    query = (
        select(ResearchCall).join(ResearchReport)
        .options(joinedload(ResearchCall.report))
        .where(
            ResearchCall.call_type == "research",
            ResearchCall.duplicate_of.is_(None),
            ResearchCall.symbol != "",
            ResearchReport.status == "read",
            ResearchReport.broker.in_(ALLOWED_NAMES),
        )
    )
    if symbols is not None:
        if not symbols:
            return []
        query = query.where(ResearchCall.symbol.in_(symbols))
    return db.execute(query).scalars().unique().all()


@logged()
def infer_from_history(db: Session, symbols: set[str] | None = None) -> int:
    """Fill in changes the report did not state, from the broker's previous call.

    Returns how many calls got a history-based action.
    """
    calls = _research_calls(db, symbols)
    by_broker_stock: dict[tuple[str, str], list[ResearchCall]] = {}
    for call in calls:
        key = (_broker_key(call.report.broker) or f"report{call.report_id}", call.symbol)
        by_broker_stock.setdefault(key, []).append(call)
    changed = 0
    for group in by_broker_stock.values():
        group.sort(key=lambda c: (_when(c), c.id))
        previous = None
        for call in group:
            if call.action_source != "report":
                action, prior = "", ""
                if previous is not None and call.rating in RANK and previous.rating in RANK:
                    diff = RANK[call.rating] - RANK[previous.rating]
                    action = "upgrade" if diff > 0 else "downgrade" if diff < 0 else "maintain"
                    prior = previous.rating_raw or previous.rating.title()
                if (call.rating_action, call.prior_rating_raw) != (action, prior):
                    call.rating_action, call.prior_rating_raw = action, prior
                    call.action_source = "history" if action else ""
                    call.action_quote = ""
                    changed += bool(action)
            if call.rating in RANK:
                previous = call
    db.commit()
    return changed


def classify(call: ResearchCall) -> str:
    """new_buy | downgrade_to_sell | other_change | "" (no known change)."""
    action, rating = call.rating_action, call.rating
    prior = _prior_bucket(call)
    if rating == "buy" and (action == "initiate" or (action == "upgrade" and prior != "buy")):
        return "new_buy"
    if rating == "sell" and (action == "initiate" or (action == "downgrade" and prior != "sell")):
        return "downgrade_to_sell"
    if action in ("upgrade", "downgrade") or (action == "initiate" and rating):
        return "other_change"
    return ""


def _prior_bucket(call: ResearchCall) -> str:
    from .extract import normalise_rating

    return normalise_rating(call.prior_rating_raw) if call.prior_rating_raw else ""


def _row(call: ResearchCall) -> dict:
    report = call.report
    when = _when(call)
    return {
        "call_id": call.id, "report_id": report.id, "broker": report.broker or "Broker",
        "company_name": call.company_name, "symbol": call.symbol, "exchange": call.exchange,
        "rating_raw": call.rating_raw, "rating": call.rating, "prior_rating_raw": call.prior_rating_raw,
        "action": call.rating_action, "action_source": call.action_source, "action_quote": call.action_quote,
        "change": describe(call), "text": call_text(call),
        "target_price": call.target_price, "prior_target": call.prior_target,
        "price_in_report": call.price_in_report, "currency": call.currency,
        "reason": (call.summary or [""])[1] if len(call.summary or []) > 1 else "",
        "kind": report.kind, "source_url": report.source_url,
        "pdf_url": f"/api/research/reports/{report.id}/pdf" if report.file_path else "",
        "date": when.isoformat() if when else None,
    }


def rating_changes(db: Session, days: int = 7) -> dict:
    """The New Buys / Downgrades to Sell lists (each broker's latest call per stock)."""
    lists: dict[str, list[dict]] = {"new_buys": [], "downgrades_to_sell": [], "other_changes": []}
    names = {"new_buy": "new_buys", "downgrade_to_sell": "downgrades_to_sell", "other_change": "other_changes"}
    for call in recent_calls(db, days=days, limit=1000):
        kind = classify(call)
        if kind:
            lists[names[kind]].append(_row(call))
    return {
        **lists, "days": days, "as_of": datetime.utcnow().isoformat() + "Z",
        "method": (
            "A change is shown only when the report or headline states it (quote checked against "
            "the text) or the same broker's previous call on the stock had a different rating. "
            "Accumulate/Add count as Buy, Reduce as Sell."
        ),
    }

