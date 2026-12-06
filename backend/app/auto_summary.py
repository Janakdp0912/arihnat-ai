"""Background job: let the news agent summarise the newest unsummarised stories.

Runs on an interval while an exchange session is open, so summaries appear on
their own during market hours without making the live stream wait.
"""

from __future__ import annotations

import logging
import sys
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import func, select

from .config import settings
from .db import SessionLocal
from .market_session import market_context
from .models import NewsAgentSummary, NewsItem

log = logging.getLogger(__name__)
PROJECT_ROOT = Path(__file__).resolve().parents[2]


def pending_news_ids(limit: int, lookback_minutes: int = 180) -> list[int]:
    cutoff = datetime.utcnow() - timedelta(minutes=lookback_minutes)
    effective = func.coalesce(NewsItem.published_at, NewsItem.fetched_at)
    db = SessionLocal()
    try:
        stmt = (
            select(NewsItem.id)
            .outerjoin(NewsAgentSummary, NewsAgentSummary.news_item_id == NewsItem.id)
            .where(
                effective >= cutoff,
                NewsAgentSummary.id.is_(None),
                NewsItem.is_demo.is_(False),
            )
            .order_by(effective.desc())
            .limit(limit)
        )
        return [int(value) for value in db.execute(stmt).scalars().all()]
    finally:
        db.close()


def run_auto_summaries() -> dict:
    if not settings.auto_summary_enabled:
        return {"skipped": "disabled"}
    ctx = market_context()
    if not (ctx["india"]["open"] or ctx["us"]["open"]):
        return {"skipped": "market closed"}

    ids = pending_news_ids(settings.auto_summary_limit)
    if not ids:
        return {"summarised": 0}

    for path in (str(PROJECT_ROOT), str(PROJECT_ROOT / "backend")):
        if path not in sys.path:
            sys.path.insert(0, path)
    try:
        from agents.env import load_local_env

        load_local_env()
        from agents.news_agent import run_news_summaries
    except ImportError as exc:  # pragma: no cover
        log.warning("auto summaries unavailable: %s", exc)
        return {"error": "agents package unavailable"}

    try:
        result = run_news_summaries(ids)
    except Exception as exc:  # noqa: BLE001 - never kill the scheduler
        log.warning("auto summary job failed: %s", exc)
        return {"error": str(exc)[:240]}
    log.info("auto summaries: %s", result)
    return result
