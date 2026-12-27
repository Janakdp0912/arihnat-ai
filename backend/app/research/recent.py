"""Recent brokerage calls from the Reports pipeline, for other tabs.

The Morning list and the Home briefing use these instead of the old
headline-based rating extraction. Only research calls count (not short-term
technical trades), one per broker and stock, from reports the AI has read.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from ..brokers import ALLOWED_NAMES
from .consolidate import _broker_key, _when
from .models import ResearchCall, ResearchReport

CURRENCY = {"INR": "₹", "USD": "$"}


def recent_calls(db: Session, days: int = 7, limit: int = 200) -> list[ResearchCall]:
    """Newest first; one call per broker and stock (that broker's latest view)."""
    since = datetime.utcnow() - timedelta(days=days)
    rows = db.execute(
        select(ResearchCall).join(ResearchReport)
        .options(joinedload(ResearchCall.report))
        .where(
            ResearchCall.duplicate_of.is_(None),
            ResearchCall.call_type == "research",
            ResearchCall.symbol != "",
            ResearchReport.status == "read",
            ResearchReport.broker.in_(ALLOWED_NAMES),
            ResearchReport.discovered_at >= since - timedelta(days=30),
        )
    ).scalars().unique().all()
    rows = [c for c in rows if _when(c) >= since]
    rows.sort(key=_when, reverse=True)
    latest: dict[tuple[str, str], ResearchCall] = {}
    for call in rows:
        key = (_broker_key(call.report.broker) or f"report{call.report_id}", call.symbol)
        latest.setdefault(key, call)
    return list(latest.values())[:limit]


def _money(value: float | None, currency: str) -> str:
    if value is None:
        return ""
    return f"{CURRENCY.get(currency, currency + ' ')}{value:,.0f}"


def target_move(call: ResearchCall) -> str:
    """'raises target' / 'cuts target' / 'keeps target' / '' (no prior target given)."""
    if call.target_price is None or call.prior_target is None:
        return ""
    if call.target_price > call.prior_target:
        return "raises target"
    if call.target_price < call.prior_target:
        return "cuts target"
    return "keeps target"


def rating_label(call: ResearchCall) -> str:
    """The broker's rating word, or the target when only a target was reported."""
    if call.rating_raw or call.rating:
        return call.rating_raw or call.rating.title()
    if call.target_price is not None:
        return f"TP {_money(call.target_price, call.currency)}"
    return "Call"


def describe(call: ResearchCall) -> str:
    """'upgraded to Buy from Hold' / 'initiated at Sell' / "" when no change is known."""
    rating = call.rating_raw or call.rating.title()
    if call.rating_action == "initiate" and rating:
        return f"initiated at {rating}"
    if call.rating_action in ("upgrade", "downgrade") and rating:
        verb = "upgraded" if call.rating_action == "upgrade" else "downgraded"
        prior = f" from {call.prior_rating_raw}" if call.prior_rating_raw else ""
        return f"{verb} to {rating}{prior}"
    return ""


def call_text(call: ResearchCall) -> str:
    """'Motilal Oswal: Buy Tata Steel, target ₹186 (was ₹190)' — only stored numbers."""
    broker = call.report.broker or "Broker"
    rating = call.rating_raw or call.rating.title()
    change = describe(call)
    if change:  # 'Motilal Oswal: Tata Steel upgraded to Buy from Neutral'
        text = f"{broker}: {call.company_name or call.symbol} {change}"
    else:
        text = f"{broker}: {rating + ' ' if rating else ''}{call.company_name or call.symbol}"
    if call.target_price is not None:
        text += f", target {_money(call.target_price, call.currency)}"
        if call.prior_target is not None and call.prior_target != call.target_price:
            text += f" (was {_money(call.prior_target, call.currency)})"
    if call.report.kind == "news":
        text += " · reported in news"
    return text
